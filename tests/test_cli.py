"""Real loopback host lifecycle plus public CLI utility tests; no external services."""
from __future__ import annotations

import json
import multiprocessing
import os
import sys
import time
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import httpx
import pytest

from sketchbook import __main__ as cli
from sketchbook.errors import AppError
from sketchbook.models import PublishRequest
from sketchbook.packages import publish_asset
from conftest import png
from sketchbook.workorders import execute_asset_candidate, execute_asset_request, execute_workorder

ROOT = Path(__file__).resolve().parents[1]


def _serve(workspace, ready, log_path):
    sys.argv = ['sketchbook', '--port', '0', '--data-dir', str(workspace), '--ready-file', str(ready)]
    with log_path.open('w') as log, redirect_stdout(log), redirect_stderr(log):
        cli.main()


@pytest.fixture
def served_host(tmp_path):
    ready = tmp_path / 'ready.json'
    workspace = tmp_path / 'workspace'
    log_path = tmp_path / 'host.log'
    # Spawn owns the interpreter process directly, including on Windows where
    # invoking a venv's python.exe otherwise adds a separate redirector process.
    process = multiprocessing.get_context('spawn').Process(target=_serve, args=(workspace, ready, log_path))
    process.start()
    try:
        deadline = time.monotonic() + 12
        while not ready.exists() and process.is_alive() and time.monotonic() < deadline:
            time.sleep(.05)
        assert ready.exists(), log_path.read_text() if log_path.exists() else 'Host produced no log.'
        record = json.loads(ready.read_text())
        assert record['pid'] == process.pid
        assert len(record['workspace_id']) == 32
        with httpx.Client(base_url=record['url'], timeout=8, trust_env=False) as client:
            bootstrap = client.get('/api/bootstrap')
            assert bootstrap.status_code == 200
            assert bootstrap.json()['workspace_id'] == record['workspace_id']
            client.headers['X-Sketchbook-Token'] = bootstrap.json()['token']
            yield client, workspace, int(record['url'].rsplit(':', 1)[1])
    finally:
        process.terminate()
        process.join(timeout=5)
        if process.is_alive():
            process.kill()
            process.join(timeout=5)
        assert not process.is_alive(), 'Owned test host did not exit.'
        process.close()


def test_real_http_host_static_modules_and_portable_copy(served_host):
    client, workspace, _ = served_host
    page = client.get('/')
    assert page.status_code == 200
    assert 'Predictive Sketchbook' in page.text
    assert "script-src 'self'" in page.headers['content-security-policy']
    for file in (ROOT / 'web').rglob('*'):
        if file.is_file() and file.suffix in {'.js', '.css', '.html'}:
            response = client.get('/' + file.relative_to(ROOT / 'web').as_posix())
            assert response.status_code == 200, file.name
            assert response.content == file.read_bytes()
    project = client.post('/api/projects', json={'title': 'Real HTTP project'}).json()
    identifier = project['id']
    assert client.get(f'/api/projects/{identifier}').json()['project']['title'] == 'Real HTTP project'
    snapshot = client.get(f'/api/projects/{identifier}/backup')
    assert snapshot.content.startswith(b'SQLite format 3')
    copy = client.post('/api/projects/import', content=snapshot.content)
    assert copy.status_code == 200
    assert copy.json()['id'] != identifier
    assert list(workspace.rglob('*.pskb'))


def test_asset_request_plans_without_backend_selection_over_real_http(served_host, tmp_path):
    client, _, port = served_host
    project = client.post('/api/projects', json={'title': 'Request direction'}).json()
    identifier = project['id']
    asset = client.post(f'/api/projects/{identifier}/assets', json={'name': 'A quiet owl'}).json()
    request = tmp_path / 'request.json'
    request.write_text(json.dumps({'project_id': identifier, 'asset_id': asset['id'],
                                   'representation': 'static.rgba',
                                   'request': 'A graphite owl with round glasses.'}))
    result = execute_asset_request(request, port)
    assert result['schema_version'] == 'asset-request-plan/v1'
    assert result['execution']['provider_selected'] is None
    assert result['direction'] == 'A graphite owl with round glasses.'
    assert client.get(f'/api/projects/{identifier}').json()['jobs'] == []


def test_workorder_preflight_and_submission_gates_over_real_http(served_host, tmp_path):
    client, _, port = served_host
    project = client.post('/api/projects', json={'title': 'Schema direction'}).json()
    identifier = project['id']
    asset = client.post(f'/api/projects/{identifier}/assets', json={'name': 'A quiet owl'}).json()
    order = tmp_path / 'order.json'
    order.write_text(json.dumps({'project_id': identifier, 'asset_id': asset['id'],
                                'kind': 'anchor', 'provider': 'openai',
                                'direction': 'A graphite owl with round glasses.'}))
    result = execute_workorder(order, port, False, False)
    assert not result['submitted']
    assert 'graphite owl' in result['plan']['resolved_prompt']
    with pytest.raises(AppError, match='acknowledge-external'):
        execute_workorder(order, port, True, False)
    with pytest.raises(AppError, match='idempotency_key'):
        execute_workorder(order, port, True, True)
    assert client.get(f'/api/projects/{identifier}').json()['jobs'] == []


def test_workspace_lock_is_exclusive_and_releasable(tmp_path):
    lock = cli.WorkspaceLock(tmp_path)
    try:
        with pytest.raises(SystemExit, match='already open'):
            cli.WorkspaceLock(tmp_path)
    finally:
        lock.close()
    cli.WorkspaceLock(tmp_path).close()


def test_default_workspace_honors_local_app_data(monkeypatch, tmp_path):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    assert cli.default_root() == tmp_path / 'PredictiveSketchbook'


def test_inspect_project_command(book, monkeypatch, capsys):
    _, _, store, _, _ = book
    monkeypatch.setattr(sys, 'argv', ['sketchbook', 'inspect-project', str(store.path)])
    cli.main()
    assert json.loads(capsys.readouterr().out)['title'] == 'Synthetic test book'


def test_validate_package_command(book, tmp_path, monkeypatch, capsys):
    _, _, store, aid, _ = book
    publication = publish_asset(store, aid, PublishRequest(expected_revision=store.asset(aid)['revision'],
                                    version='1.0.0', clip_ids=[], rights_acknowledged=True))
    with store.connection() as db:
        archive = db.execute('SELECT archive FROM publications WHERE id=?', (publication['id'],)).fetchone()[0]
    package = tmp_path / 'synthetic.sketchasset'
    package.write_bytes(archive)
    monkeypatch.setattr(sys, 'argv', ['sketchbook', 'validate-package', str(package)])
    cli.main()
    assert json.loads(capsys.readouterr().out)['valid'] is True


@pytest.mark.parametrize('arguments', [['--port', '7'], ['inspect-project'], ['validate-package'], ['request'], ['candidate'], ['direct']])
def test_cli_rejects_missing_or_invalid_arguments(monkeypatch, arguments):
    monkeypatch.setattr(sys, 'argv', ['sketchbook', *arguments])
    with pytest.raises(SystemExit) as caught:
        cli.main()
    assert caught.value.code == 2



def test_asset_request_candidate_ingestion_over_real_http(served_host, tmp_path):
    client, _, port = served_host
    project = client.post('/api/projects', json={'title': 'Candidate handoff'}).json()
    identifier = project['id']
    asset = client.post(f'/api/projects/{identifier}/assets', json={'name': 'Request owl'}).json()
    request = tmp_path / 'request.json'
    request.write_text(json.dumps({
        'project_id': identifier,
        'asset_id': asset['id'],
        'representation': 'static.rgba',
        'request': 'A polished graphite owl.',
    }))
    media = tmp_path / 'candidate.png'
    media.write_bytes(png())
    result = execute_asset_candidate(request, media, port, 'assistant-generated')
    assert result['request_plan']['execution']['status']=='candidate-required'
    assert result['request_plan']['execution']['provider_selected'] is None
    candidate=result['candidate']
    assert candidate['status']=='candidate'
    assert candidate['provenance']['request_hash']==result['request_plan']['request_hash']
    assert candidate['provenance']['source_origin']=='assistant-generated'
    current=client.get(f'/api/projects/{identifier}').json()
    assert current['assets'][0]['anchor_id'] is None
    assert current['jobs']==[]



def test_ready_locator_and_live_workspace_identity_are_both_required(served_host, tmp_path):
    client, workspace, port = served_host
    project = client.post('/api/projects', json={'title': 'Authority test'}).json()
    pid = project['id']
    asset = client.post(f'/api/projects/{pid}/assets', json={'name':'Authority owl'}).json()
    request = tmp_path / 'request.json'
    request.write_text(json.dumps({'project_id':pid,'asset_id':asset['id'],
                                   'representation':'static.rgba','request':'Draw a little owl.'}))
    true_id = client.get('/api/bootstrap').json()['workspace_id']
    ready = tmp_path / 'authority-ready.json'
    ready.write_text(json.dumps({'url':f'http://127.0.0.1:{port}',
                                  'pid':456,'workspace_id':true_id}))
    chosen_port, chosen_id = cli.resolve_local_target(3178, ready, true_id)
    assert (chosen_port, chosen_id)==(port, true_id)
    plan = execute_asset_request(request, chosen_port, chosen_id)
    assert plan['project_id']==pid
    with pytest.raises(AppError, match='different workspace'):
        execute_asset_request(request, port, '0' * 32)
    with pytest.raises(AppError, match='different workspace'):
        cli.resolve_local_target(3178, ready, '0' * 32)
    assert client.get(f'/api/projects/{pid}').json()['jobs']==[]


@pytest.mark.parametrize('bad_url',[
    'http://example.com:3178',
    'http://127.0.0.1:3178/redirect',
    'http://127.0.0.1:3178?unsafe=1',
    'https://127.0.0.1:3178',
    'http://127.0.0.1:1',
])
def test_ready_locator_rejects_untrusted_or_remote_endpoints(tmp_path,bad_url):
    ready=tmp_path/'bad-ready.json'
    ready.write_text(json.dumps({'url':bad_url,'pid':12,'workspace_id':'a'*32}))
    with pytest.raises(AppError, match='Ready file is missing or invalid'):
        cli.resolve_local_target(3178,ready,None)



def test_cli_ready_file_dispatches_to_live_verified_workspace(served_host,tmp_path,monkeypatch,capsys):
    client,_,port=served_host
    project=client.post('/api/projects',json={'title':'Expected project'}).json()
    asset=client.post(f"/api/projects/{project['id']}/assets",json={'name':'Owl candidate'}).json()
    request=tmp_path/'request.json'
    request.write_text(json.dumps({
        'project_id':project['id'],'asset_id':asset['id'],
        'representation':'static.rgba','request':'An owl wearing glasses.',
    }))
    workspace_id=client.get('/api/bootstrap').json()['workspace_id']
    ready=tmp_path/'host.json'
    ready.write_text(json.dumps({
        'url':f'http://127.0.0.1:{port}','workspace_id':workspace_id,'pid':123,
    }))
    monkeypatch.setattr(sys,'argv',[
        'sketchbook','request',str(request),'--ready-file',str(ready),
        '--expect-workspace-id',workspace_id,
    ])
    cli.main()
    plan=json.loads(capsys.readouterr().out)
    assert plan['asset']['id']==asset['id']
    assert plan['execution']['status']=='candidate-required'
    assert client.get(f"/api/projects/{project['id']}").json()['anchors']==[]



def test_ready_file_cleanup_preserves_unrelated_host_record(tmp_path):
    path=tmp_path/'ready.json'
    first={'url':'http://127.0.0.1:3178','pid':123,'workspace_id':'a'*32}
    second={'url':'http://127.0.0.1:3179','pid':456,'workspace_id':'b'*32}
    path.write_text(json.dumps(second))
    cli.remove_ready_file_if_owned(path,first)
    assert json.loads(path.read_text())==second
    cli.remove_ready_file_if_owned(path,second)
    assert not path.exists()



def test_candidate_rejects_wrong_workspace_before_any_import(served_host,tmp_path):
    client, _, port = served_host
    project=client.post('/api/projects',json={'title':'Identity guard'}).json()
    aid=client.post(f"/api/projects/{project['id']}/assets",json={'name':'Guarded owl'}).json()['id']
    request=tmp_path/'candidate-request.json'
    request.write_text(json.dumps({
        'project_id':project['id'],'asset_id':aid,'representation':'static.rgba',
        'request':'Make a graphite owl.'
    }))
    candidate=tmp_path/'candidate.png'
    candidate.write_bytes(png())
    with pytest.raises(AppError,match='different workspace'):
        execute_asset_candidate(request,candidate,port,'assistant-generated','0'*32)
    current=client.get(f"/api/projects/{project['id']}").json()
    assert current['assets'][0]['revision']==0
    assert current['anchors']==[]
    assert current['jobs']==[]
