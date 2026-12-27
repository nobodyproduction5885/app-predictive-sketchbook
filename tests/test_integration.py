from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import types

from jsonschema import Draft202012Validator
import pytest

from sketchbook import __main__ as cli
from sketchbook import integration
from sketchbook.integration import integration_manifest, integration_schema


ROOT = Path(__file__).resolve().parents[1]


def test_integration_manifest_is_deterministic_and_consumer_independent():
    first = integration_manifest()
    second = integration_manifest()
    assert first == second
    Draft202012Validator(integration_schema()).validate(first)
    encoded = json.dumps(first, sort_keys=True, separators=(",", ":"))
    assert str(ROOT) not in encoded
    assert first["product"]["role"] == "visual-asset-review-publication"
    assert first["product"]["generation_quality_status"] == "not-benchmarked"
    assert first["dependencies"]["organization_runtime"] == []
    assert "ai-video" not in first["dependencies"]["core"]
    assert "ai-video" not in first["dependencies"]["optional"]


def test_integration_manifest_contract_hashes_match_repository_bytes():
    manifest = integration_manifest()
    records = {item["name"]: item for item in manifest["contracts"]}
    for name in ["asset-package/v1", "asset-request/v1", "work-order/v1"]:
        record = records[name]
        data = (ROOT / record["schema_path"]).read_bytes()
        import hashlib
        assert hashlib.sha256(data).hexdigest() == record["schema_sha256"]
    assert records["asset-request/v1"]["direction"] == "input"
    assert records["asset-request/v1"]["status"] == "implemented"
    assert records["asset-readiness/v1"]["schema_path"] is None


def test_integration_cli_exports_manifest_and_schema(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["sketchbook", "integration-manifest"])
    cli.main()
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["schema"] == "predictive-sketchbook-integration/v1"

    monkeypatch.setattr("sys.argv", ["sketchbook", "integration-schema"])
    cli.main()
    schema = json.loads(capsys.readouterr().out)
    Draft202012Validator(schema).validate(manifest)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


@pytest.fixture
def source_tree(tmp_path, monkeypatch):
    root = tmp_path / 'source'
    for relative in (*integration.IDENTITY_FILES, *integration.CONTRACT_FILES.values()):
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, destination)
    monkeypatch.setattr(integration, 'ROOT', root)
    return root


def freeze(monkeypatch, root, data, expected_digest=None):
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(integration, 'ROOT', root)
    binding = types.ModuleType('_sketchbook_build_identity')
    binding.IDENTITY_SHA256 = expected_digest or hashlib.sha256(data).hexdigest()
    monkeypatch.setitem(sys.modules, binding.__name__, binding)
    record = root / 'sketchbook' / integration.IDENTITY_RECORD_NAME
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_bytes(data)
    return record


def test_source_identity_preserves_exact_v1_bytes_and_ignores_build_records(source_tree):
    manifest = integration_manifest()
    files = [{'path': name, 'sha256': hashlib.sha256((source_tree / name).read_bytes()).hexdigest()}
             for name in integration.IDENTITY_FILES]
    assert manifest['source_identity']['files'] == files
    assert manifest['source_identity']['sha256'] == hashlib.sha256(canonical(files)).hexdigest()
    (source_tree / 'sketchbook' / integration.IDENTITY_RECORD_NAME).write_bytes(b'not a source input')
    assert integration_manifest() == manifest
    # Even a line-ending-only change is a raw-byte identity change.
    path = source_tree / integration.IDENTITY_FILES[0]
    path.write_bytes(path.read_bytes() + b'\r\n')
    changed = integration_manifest()
    assert changed['source_identity']['sha256'] != manifest['source_identity']['sha256']
    assert changed['contracts'] == manifest['contracts']
    path = source_tree / integration.CONTRACT_FILES['asset-package/v1']
    path.write_bytes(path.read_bytes() + b'\n')
    schema_changed = integration_manifest()
    assert schema_changed['source_identity'] == changed['source_identity']
    assert schema_changed['contracts'][0]['schema_sha256'] != changed['contracts'][0]['schema_sha256']


def test_build_preparation_is_deterministic_and_tracks_source(source_tree, tmp_path):
    spec = importlib.util.spec_from_file_location('prepare_identity', ROOT / 'scripts/prepare-integration-identity.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    first, second = tmp_path / 'first', tmp_path / 'second'
    module.prepare_identity(first)
    module.prepare_identity(second)
    for name in (integration.IDENTITY_RECORD_NAME, '_sketchbook_build_identity.py'):
        assert (first / name).read_bytes() == (second / name).read_bytes()
    record = (first / integration.IDENTITY_RECORD_NAME).read_bytes()
    assert json.loads(record) == integration.source_identity_record()
    binding = (first / '_sketchbook_build_identity.py').read_text(encoding='ascii')
    assert binding == f'IDENTITY_SHA256 = "{hashlib.sha256(record).hexdigest()}"\n'
    assert str(source_tree).encode() not in record
    (source_tree / integration.IDENTITY_FILES[0]).write_bytes(b'# different source bytes\n')
    module.prepare_identity(first)
    assert (first / integration.IDENTITY_RECORD_NAME).read_bytes() != record
    assert (first / '_sketchbook_build_identity.py').read_text(encoding='ascii') != binding


def test_frozen_manifest_matches_source_without_checkout_or_services(tmp_path, monkeypatch):
    expected = integration_manifest()
    data = canonical(integration.source_identity_record()) + b'\n'
    root = tmp_path / 'frozen'
    freeze(monkeypatch, root, data)
    assert not (root / integration.IDENTITY_FILES[0]).exists()

    def denied(*args, **kwargs):
        raise AssertionError('Integration export must not use source, processes, or network')

    monkeypatch.setattr(integration, 'source_identity_record', denied)
    monkeypatch.setattr(socket, 'socket', denied)
    monkeypatch.setattr(subprocess, 'Popen', denied)
    first, second = integration_manifest(), integration_manifest()
    assert first == second == expected
    Draft202012Validator(integration_schema()).validate(first)


@pytest.mark.parametrize('mutation', [
    'schema', 'version', 'extra', 'identity-fields', 'kind', 'algorithm',
    'missing-file', 'duplicate-file', 'reordered-files', 'absolute-path', 'traversal-path',
    'file-fields', 'file-hash', 'aggregate', 'manifest-schema', 'contract-keys', 'contract-hash',
])
def test_frozen_identity_rejects_inconsistent_records(tmp_path, monkeypatch, mutation):
    record = integration.source_identity_record()
    identity = record['source_identity']
    if mutation == 'schema': record['schema'] = 'unknown/v1'
    elif mutation == 'version': record['product_version'] = '999.0.0'
    elif mutation == 'extra': record['private_state'] = 'must not be emitted'
    elif mutation == 'identity-fields': identity['git_commit'] = 'not the source identity'
    elif mutation == 'kind': identity['kind'] = 'git-commit'
    elif mutation == 'algorithm': identity['algorithm'] = 'md5'
    elif mutation == 'missing-file': identity['files'].pop()
    elif mutation == 'duplicate-file': identity['files'][1] = copy.deepcopy(identity['files'][0])
    elif mutation == 'reordered-files': identity['files'].reverse()
    elif mutation == 'absolute-path': identity['files'][0]['path'] = 'C:/private/source.py'
    elif mutation == 'traversal-path': identity['files'][0]['path'] = '../source.py'
    elif mutation == 'file-fields': identity['files'][0]['contents'] = 'not allowed'
    elif mutation == 'file-hash': identity['files'][0]['sha256'] = 'Z' * 64
    elif mutation == 'aggregate': identity['sha256'] = '0' * 64
    elif mutation == 'manifest-schema': identity['manifest_schema_sha256'] = '0' * 64
    elif mutation == 'contract-keys': record['contract_schema_hashes']['private/path'] = '0' * 64
    elif mutation == 'contract-hash': record['contract_schema_hashes']['schemas/work-order.schema.json'] = None
    # Supply a matching outer digest to exercise validation beyond corruption detection.
    freeze(monkeypatch, tmp_path, canonical(record))
    with pytest.raises(integration.PackagedIdentityError, match='missing or invalid'):
        integration_manifest()


@pytest.mark.parametrize('data', [b'{', b'\xff', b'[]', b'null', b'{"schema":1,"schema":2}', b'x' * 65537],
                         ids=['truncated', 'encoding', 'array', 'null', 'duplicate-key', 'oversized'])
def test_frozen_identity_rejects_malformed_data(tmp_path, monkeypatch, data):
    freeze(monkeypatch, tmp_path, data)
    with pytest.raises(integration.PackagedIdentityError):
        integration_manifest()


@pytest.mark.parametrize('failure', ['missing-record', 'missing-binding', 'changed-file-digest', 'changed-contract-digest'])
def test_frozen_identity_missing_or_foreign_record_never_falls_back(source_tree, monkeypatch, failure):
    record = integration.source_identity_record()
    original = canonical(record)
    if failure == 'changed-file-digest':
        record['source_identity']['files'][0]['sha256'] = '0' * 64
        record['source_identity']['sha256'] = hashlib.sha256(canonical(record['source_identity']['files'])).hexdigest()
    elif failure == 'changed-contract-digest':
        record['contract_schema_hashes']['schemas/work-order.schema.json'] = '0' * 64
    path = freeze(monkeypatch, source_tree, canonical(record), hashlib.sha256(original).hexdigest())
    if failure == 'missing-record': path.unlink()
    elif failure == 'missing-binding': monkeypatch.setitem(sys.modules, '_sketchbook_build_identity', None)
    # Even a valid checkout at ROOT must not replace a missing/foreign packaged record.
    with pytest.raises(integration.PackagedIdentityError):
        integration_manifest()


def test_frozen_cli_failure_has_no_manifest_or_private_details(tmp_path, monkeypatch, capsys):
    freeze(monkeypatch, tmp_path, b'{"private":"C:/private/credential"}')
    monkeypatch.setattr(sys, 'argv', ['sketchbook', 'integration-manifest'])
    with pytest.raises(SystemExit, match='Packaged integration identity is missing or invalid') as error:
        cli.main()
    assert capsys.readouterr().out == ''
    assert 'C:/private' not in str(error.value)
