from pathlib import Path
import io
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from sketchbook.api import create_app
from sketchbook.models import AssetCreate, ProjectCreate
from sketchbook.store import Workspace


def png(color=(90, 100, 110, 255), size=(64, 64)):
    out = io.BytesIO()
    Image.new('RGBA', size, color).save(out, format='PNG')
    return out.getvalue()


@pytest.fixture
def image():
    return png()


@pytest.fixture
def book(tmp_path):
    workspace = Workspace(tmp_path / 'workspace')
    identifier, store = workspace.create(ProjectCreate(title='Synthetic test book'))
    asset = store.add_asset(AssetCreate(name='Test Owl', description='Synthetic owl', identity='Round spectacles'))
    anchor = store.add_anchor(asset['id'], png(), {'origin': 'synthetic-test-fixture'})
    store.review_anchor(anchor['id'], 'approved', store.asset(asset['id'])['revision'], '')
    return workspace, identifier, store, asset['id'], anchor['id']


@pytest.fixture
def api(tmp_path):
    app = create_app(tmp_path / 'api', Path(__file__).parents[1] / 'web', testing=True)
    with TestClient(app) as client:
        state = client.get('/api/bootstrap').json()
        client.headers['X-Sketchbook-Token'] = state['token']
        yield client, app
