from fastapi.testclient import TestClient
from clipper.config import Settings
from clipper.main import create_app
from test_phase1 import make_video, FakeYouTube, fake_transcriber, REQUEST


class FakeLive(FakeYouTube):
    def capture(self, url, destination, seconds, progress, stopped):
        assert seconds == 30
        assert not stopped()
        result = self.download(url, destination, progress)
        result['live_status'] = 'captured'
        return result


def test_capture_flows_into_transcription(tmp_path):
    source = tmp_path / 'source.mp4'
    make_video(source)
    with TestClient(create_app(Settings(tmp_path / 'storage'), fake_transcriber, live_source=FakeLive(source))) as client:
        response = client.post('/api/streams', json={**REQUEST, 'capture_seconds': 30})
        assert response.status_code == 202, response.text
        video_id = response.json()['id']
        video = client.get(f'/api/videos/{video_id}').json()
        assert video['status'] == 'ready', video
        assert video['metadata']['live_status'] == 'captured'
        assert client.post(f'/api/streams/{video_id}/stop', json={}).status_code == 409
        assert client.post('/api/streams', json={**REQUEST, 'capture_seconds': 301}).status_code == 422


def test_interrupted_capture_cannot_be_reused_as_a_complete_source(tmp_path):
    class Interrupted:
        def capture(self, url, destination, seconds, progress, stopped):
            destination.write_bytes(b'partial')
            raise RuntimeError('interrupted')
    with TestClient(create_app(Settings(tmp_path / 'storage'), fake_transcriber, live_source=Interrupted())) as client:
        video_id = client.post('/api/streams', json={**REQUEST, 'capture_seconds': 30}).json()['id']
        assert client.get(f'/api/videos/{video_id}').json()['status'] == 'failed'
        assert client.post(f'/api/videos/{video_id}/retry').status_code == 409
        assert client.post(f'/api/videos/{video_id}/workflow', json={}).status_code == 409
        assert not list((tmp_path / 'storage' / 'sources').iterdir())
