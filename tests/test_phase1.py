import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from clipper.config import Settings  # noqa: E402
from clipper.main import create_app  # noqa: E402
from clipper.services.media import probe_video  # noqa: E402


def make_video(path: Path) -> None:
    subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "color=c=blue:s=320x180:r=15:d=3",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000:duration=3",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path),
    ], check=True)


def fake_transcriber(audio: Path, _: Settings) -> dict:
    assert audio.exists() and audio.stat().st_size > 0
    return {"language": "en", "segments": [{"start": 0.2, "end": 1.2,
            "text": "Hello world", "words": [
                {"start": 0.2, "end": 0.6, "text": "Hello", "probability": 0.99},
                {"start": 0.7, "end": 1.2, "text": "world", "probability": 0.98}]}]}


class FakeYouTube:
    def __init__(self, source: Path):
        self.source = source
        self.downloads = 0

    def metadata(self, url):
        return {**probe_video(self.source), 'url': url, 'youtube_id': 'abcdefghijk', 'title': 'Fixture recording'}

    def download(self, url, destination, progress):
        import shutil
        self.downloads += 1
        shutil.copyfile(self.source, destination)
        progress(40)
        return self.metadata(url)


REQUEST = {'url': 'https://youtu.be/abcdefghijk', 'authorized': True, 'download_permitted': True, 'automatic': False}


def test_ingest_transcribe_cache_and_export(tmp_path: Path) -> None:
    source = tmp_path / 'input.mp4'
    make_video(source)
    youtube = FakeYouTube(source)
    app = create_app(Settings(storage_dir=tmp_path / 'storage'), fake_transcriber, youtube_source=youtube)
    with TestClient(app) as client:
        response = client.post('/api/videos', json=REQUEST)
        assert response.status_code == 202, response.text
        video_id = response.json()['id']
        video = client.get(f'/api/videos/{video_id}').json()
        assert video['status'] == 'ready'
        assert video['progress'] == 100
        assert client.post('/api/videos', json=REQUEST).json()['id'] == video_id
        assert youtube.downloads == 1
        transcript = client.get(f'/api/videos/{video_id}/transcript').json()
        assert transcript['segments'][0]['words'][1]['start'] == 0.7
        clip = client.post(f'/api/videos/{video_id}/clips', json={'start_time': 0.5, 'end_time': 2.0})
        assert clip.status_code == 201, clip.text
        output = tmp_path / 'storage' / 'clips' / f"{clip.json()['id']}.mp4"
        assert 1.3 < probe_video(output)['duration'] < 1.7
        assert client.get(clip.json()['download_url']).status_code == 200
        assert client.post(f'/api/videos/{video_id}/clips', json={'start_time': 0, 'end_time': 99}).status_code == 422


def test_reject_invalid_input(tmp_path: Path) -> None:
    app = create_app(Settings(storage_dir=tmp_path / 'storage'), fake_transcriber)
    with TestClient(app) as client:
        assert client.post('/api/videos', json={**REQUEST, 'authorized': False}).status_code == 400
        assert client.post('/api/videos', json={**REQUEST, 'download_permitted': False}).status_code == 400
        for url in ['http://localhost/a', 'https://youtube.com.evil.com/watch?v=abcdefghijk',
                    'https://127.0.0.1/', 'https://youtube.com@127.0.0.1/', 'file:///etc/passwd',
                    'https://www.youtube.com/playlist?list=abc', 'https://youtu.be/short']:
            assert client.post('/api/videos', json={**REQUEST, 'url': url}).status_code == 422
        assert client.post('/api/videos', files={'file': ('x.mp4', b'bad')}).status_code == 422
        assert not list((tmp_path / 'storage' / 'sources').iterdir())


def test_failed_job_retry_and_restart(tmp_path):
    source = tmp_path / 'input.mp4'
    make_video(source)
    youtube = FakeYouTube(source)
    attempts = []
    def flaky(audio, settings):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError('private details')
        return fake_transcriber(audio, settings)
    with TestClient(create_app(Settings(storage_dir=tmp_path / 'storage'), flaky, youtube_source=youtube)) as client:
        video_id = client.post('/api/videos', json=REQUEST).json()['id']
        assert client.get(f'/api/videos/{video_id}').json()['status'] == 'failed'
        assert client.post(f'/api/videos/{video_id}/retry').status_code == 202
        assert client.get(f'/api/videos/{video_id}').json()['status'] == 'ready'
        assert youtube.downloads == 1
        assert client.post(f'/api/videos/{video_id}/retry').status_code == 409
