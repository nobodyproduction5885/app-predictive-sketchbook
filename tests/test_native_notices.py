"""Notice coverage gates remain testable without native build tools installed."""
import copy
import importlib.util
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('native_notices', ROOT / 'scripts/native_notices.py')
notices = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notices)


def document(reverse=False):
    inventory = notices.Inventory()
    for name in (('second', 'first') if reverse else ('first', 'second')):
        license_ref = inventory.text(('Copyright ' + name + '\nPermission text.\n').encode(), 'fixture/' + name)
        inventory.component(name, name=name, version='1.0', distribution='bundled', licenses=[license_ref])
    return inventory.finish(host={'files': [{'path': 'library.dll', 'component': 'first'}],
                                  'modules': [{'name': 'fixture', 'components': ['second']}]},
                            external=[], attributions=[])


def test_notice_output_is_independent_of_discovery_order():
    assert notices.render(document()) == notices.render(document(reverse=True))
    assert b'No project-wide source license has been selected' in notices.render(document())


@pytest.mark.parametrize('failure', ['license-list', 'license-body', 'file-owner', 'module-owner', 'duplicate-component'])
def test_notice_coverage_fails_closed(failure):
    data = document()
    if failure == 'license-list': data['components'][0]['licenses'] = []
    elif failure == 'license-body': data['license_texts'] = []
    elif failure == 'file-owner': data['host']['files'][0]['component'] = 'unknown'
    elif failure == 'module-owner': data['host']['modules'][0]['components'] = []
    elif failure == 'duplicate-component': data['components'].append(copy.deepcopy(data['components'][0]))
    with pytest.raises(notices.NoticeError):
        notices.render(data)


def test_unexpected_or_missing_payload_file_is_rejected(tmp_path):
    (tmp_path / 'host.exe').write_bytes(b'fixture')
    (tmp_path / notices.NOTICE_NAME).write_text('generated notice')
    notices.verify_file_set(tmp_path, {'host.exe'})
    (tmp_path / 'unlicensed.dll').write_bytes(b'unknown')
    with pytest.raises(notices.NoticeError, match='unlicensed.dll'):
        notices.verify_file_set(tmp_path, {'host.exe'})
    (tmp_path / 'unlicensed.dll').unlink()
    (tmp_path / 'host.exe').unlink()
    with pytest.raises(notices.NoticeError, match='host.exe'):
        notices.verify_file_set(tmp_path, {'host.exe'})


def test_notice_check_never_repairs_missing_or_stale_output(tmp_path):
    target = tmp_path / notices.NOTICE_NAME
    with pytest.raises(notices.NoticeError, match='absent or stale'):
        notices.write_or_check(target, b'expected', True)
    assert not target.exists()
    target.write_bytes(b'stale')
    with pytest.raises(notices.NoticeError):
        notices.write_or_check(target, b'expected', True)
    assert target.read_bytes() == b'stale'
    notices.write_or_check(target, b'expected', False)
    notices.write_or_check(target, b'expected', True)


@pytest.mark.parametrize('failure', ['changed-text', 'escaping-path'])
def test_supplemental_license_inputs_are_hash_and_path_bound(tmp_path, failure):
    directory = tmp_path / 'notices'
    directory.mkdir()
    (directory / 'license').write_bytes(b'changed')
    source = {'file': '../outside' if failure == 'escaping-path' else 'license',
              'sha256': notices.sha256(b'expected'), 'source': 'fixture'}
    (directory / 'native-inputs.json').write_text(json.dumps({'materials': {'fixture': source}, 'components': []}))
    with pytest.raises(notices.NoticeError):
        notices.supplemental(tmp_path, notices.Inventory())


def test_repository_supplemental_licenses_all_match_the_reviewed_hashes():
    inventory = notices.Inventory()
    policy = notices.supplemental(ROOT, inventory)
    assert policy['pydantic_core_source']['version'] == '2.46.4'
    assert policy['native_binary_hashes']
    assert all(c['licenses'] for c in inventory.components.values())
    assert all('C:\\Users\\' not in text['text'] for text in inventory.texts.values())


def test_license_text_is_inert_in_the_html_and_embedded_inventory():
    data = document()
    data['license_texts'][0]['text'] = '</script><script>alert(1)</script>'
    output = notices.render(data)
    assert b'<script>alert(1)</script>' not in output
    assert b'&lt;script&gt;alert(1)&lt;/script&gt;' in output
    assert b'\\u003c/script>' in output
