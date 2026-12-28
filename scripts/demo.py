"""Offline synthetic end-to-end demo. No YouTube, model download or provider calls."""
import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient
from clipper.config import Settings
from clipper.main import create_app
from clipper.services.media import probe_video

ROOT = Path(os.getenv('CLIPPER_DEMO_STORAGE_DIR', str(Path(__file__).resolve().parents[1] / 'storage' / 'demo'))).resolve()
TRANSCRIPT = {'language': 'en', 'segments': [
    {'start': 0, 'end': 5, 'text': 'Ask customers before you start building.', 'words': [
        {'start': i*.7, 'end': i*.7+.6, 'text': word} for i,word in enumerate('Ask customers before you start building.'.split())]},
    {'start': 6, 'end': 11, 'text': 'Feedback helps a team find its focus.', 'words': [
        {'start': 6+i*.6, 'end': 6+i*.6+.5, 'text': word} for i,word in enumerate('Feedback helps a team find its focus.'.split())]},
]}


class FixtureSource:
    def __init__(self, path): self.path = path
    def metadata(self, url):
        return {**probe_video(self.path), 'title': 'Synthetic studio demo', 'channel': 'Offline fixtures', 'url': url, 'youtube_id': 'demoVideo01'}
    def download(self, url, destination, progress):
        shutil.copyfile(self.path, destination)
        progress(40)
        return self.metadata(url)


class FixtureProvider:
    def complete(self, messages, *, schema=None):
        return json.dumps({'highlights': [
            {'start_time': s['start'], 'end_time': s['end'], 'title': title, 'pov_text': s['text'],
             'summary': 'A synthetic transcript demonstrates the editing workflow.', 'engagement_score': 88-index*5,
             'selection_reason': 'A complete, self-contained thought with a direct opening and practical information.'}
            for index,(s,title) in enumerate(zip(TRANSCRIPT['segments'], ['Ask before building', 'Find your focus']))]})


def fixture_transcriber(audio, settings):
    return json.loads(json.dumps(TRANSCRIPT))


def demo_app(root=ROOT):
    root.mkdir(parents=True, exist_ok=True)
    source = root / 'fixture.mp4'
    if not source.is_file():
        subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi',
            '-i', 'testsrc2=size=640x360:rate=15:duration=12', '-f', 'lavfi', '-i', 'anullsrc=r=16000:cl=mono',
            '-t', '12', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(source)], check=True)
    return create_app(Settings(root), fixture_transcriber, FixtureProvider(), FixtureSource(source))


def run_demo():
    with TestClient(demo_app()) as client:
        result = client.post('/api/videos', json={'url': 'https://youtu.be/demoVideo01', 'authorized': True,
                                                'download_permitted': True, 'automatic': False})
        result.raise_for_status()
        video_id = result.json()['id']
        response = client.post(f'/api/videos/{video_id}/workflow', json={
            'highlights': {'min_duration': 5, 'max_duration': 10, 'max_clips': 2}, 'editing': {'aspect': 'portrait'}})
        assert response.status_code in (202,409), response.text
        job = client.get(f'/api/videos/{video_id}/workflow').json()
        assert job['status'] == 'ready', job
        clips = client.get(f'/api/videos/{video_id}/clips').json()
        assert len(clips) >= 2, clips
        result = {'video_id': video_id, 'workflow': job, 'clips': clips, 'synthetic': True}
        (ROOT / 'demo-result.json').write_text(json.dumps(result, indent=2))
        print(json.dumps({'result': str(ROOT / 'demo-result.json'), 'clips': len(clips)}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--serve', action='store_true')
    parser.add_argument('--port', type=int, default=8010)
    args = parser.parse_args()
    if args.serve:
        import uvicorn
        uvicorn.run(demo_app(), host='127.0.0.1', port=args.port)
    else:
        run_demo()
