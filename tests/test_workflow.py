import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from clipper.config import Settings
from clipper.main import create_app
from clipper.services.workflow import run_workflow, STAGES
from test_phase1 import FakeYouTube, REQUEST, make_video, fake_transcriber
from test_highlights import FakeProvider


def test_checkpoints_resume_failed_node(tmp_path):
    calls = []
    fail = [True]
    def callback(name):
        def node(state):
            calls.append(name)
            if name == 'video_rendering' and fail[0]:
                raise RuntimeError('interrupted')
            return {'clip_ids': ['clip']} if name == 'video_rendering' else {}
        return node
    callbacks = {name: callback(name) for name in STAGES}
    try:
        run_workflow(tmp_path / 'checkpoint.sqlite', 'job', 'video', callbacks, lambda stage: None)
    except RuntimeError:
        pass
    fail[0] = False
    result = run_workflow(tmp_path / 'checkpoint.sqlite', 'job', 'video', callbacks, lambda stage: None)
    assert result['clip_ids'] == ['clip']
    assert calls.count('ingestion') == 1
    assert calls.count('highlight_detection') == 1
    assert calls.count('video_rendering') == 2
    assert calls[-1] == 'quality_validation'


def test_automatic_and_batch_api(tmp_path):
    source = tmp_path / 'source.mp4'
    make_video(source)
    youtube = FakeYouTube(source)
    app = create_app(Settings(tmp_path / 'storage'), fake_transcriber, FakeProvider([]), youtube)
    with TestClient(app) as client:
        response = client.post('/api/videos', json={**REQUEST, 'automatic': True})
        assert response.status_code == 202, response.text
        video_id = response.json()['id']
        result = client.get(f'/api/videos/{video_id}/workflow').json()
        assert result['status'] == 'ready', result
        assert result['stage'] == 'complete'
        assert client.get(f'/api/videos/{video_id}/transcript').status_code == 200
        assert client.post(f'/api/videos/{video_id}/workflow', json={}).status_code == 409
        batch = client.post('/api/batch', json={'urls': [REQUEST['url'], REQUEST['url']], 'authorized': True, 'download_permitted': True, 'automatic': False})
        assert len(batch.json()) == 1
        assert youtube.downloads == 1
        assert client.post('/api/templates', json={'name': 'Podcast', 'options': {'aspect': 'portrait'}}).status_code == 201
        assert client.get('/api/templates').json()[0]['options']['aspect'] == 'portrait'
        assert client.post(f'/api/videos/{video_id}/scenes', json={}).json() == {'scenes': [0.0]}


def test_invalid_batch_is_atomic(tmp_path):
    with TestClient(create_app(Settings(tmp_path))) as client:
        result = client.post('/api/batch', json={'urls': [REQUEST['url'], 'http://localhost'], 'authorized': True, 'download_permitted': True, 'automatic': False})
        assert result.status_code == 422
        assert client.get('/api/videos').json() == []
