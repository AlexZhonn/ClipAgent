"""Bounded, public, unencrypted HLS capture. All remote requests use guarded yt-dlp networking."""
import time
from pathlib import Path
from urllib.parse import urljoin

from clipper.config import Settings
from clipper.services.media import _run, probe_video
from clipper.services.youtube import YouTubeSource, IngestionError, youtube_url
from clipper.services.network import YouTubeDL


def playlist_segments(text: str, base: str) -> list[tuple[str, float]]:
    if '#EXTM3U' not in text or '#EXT-X-KEY:' in text or '#EXT-X-MAP:' in text:
        raise IngestionError('Only public, unencrypted MPEG-TS livestreams are supported')
    segments = []
    duration = None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('#EXTINF:'):
            try:
                duration = float(line.split(':', 1)[1].split(',')[0])
                if not 0 < duration <= 60:
                    raise ValueError()
            except ValueError:
                raise IngestionError('Invalid livestream segment duration') from None
        elif line and not line.startswith('#') and duration is not None:
            segments.append((urljoin(base, line), duration))
            duration = None
    return segments


class LiveSource(YouTubeSource):
    def capture(self, url: str, destination: Path, seconds: int, progress, stopped) -> dict:
        video_id, canonical = youtube_url(url)
        options = self._options()
        options.pop('extractor_args', None)
        folder = destination.parent / f'{destination.stem}.live'
        folder.mkdir(exist_ok=True)
        total = 0.0
        size = 0
        seen = set()
        paths = []
        deadline = time.monotonic() + seconds + 90
        try:
            with YouTubeDL(options) as ydl:
                info = ydl.extract_info(canonical, download=False)
                if not info or not info.get('is_live') or info.get('availability') not in (None, 'public', 'unlisted') or info.get('has_drm') or info.get('age_limit', 0):
                    raise IngestionError('Capture requires an unrestricted, currently live YouTube stream')
                formats = [f for f in info.get('formats', []) if f.get('protocol') in {'m3u8', 'm3u8_native'}
                           and f.get('acodec') not in (None, 'none') and f.get('vcodec') not in (None, 'none')
                           and not f.get('has_drm') and (f.get('height') or 0) <= 1080]
                if not formats:
                    raise IngestionError('No supported public HLS stream is available')
                stream = max(formats, key=lambda f: f.get('height') or 0)['url']
                while total < seconds and time.monotonic() < deadline and not stopped():
                    with ydl.urlopen(stream) as response:
                        raw = response.read(2_000_001)
                    if len(raw) > 2_000_000:
                        raise IngestionError('Livestream playlist exceeds the size limit')
                    segments = playlist_segments(raw.decode('utf-8'), stream)
                    # Begin near the current live edge, not at the start of a DVR window.
                    if not paths:
                        segments = segments[-2:]
                    for segment_url, duration in segments:
                        if segment_url in seen:
                            continue
                        seen.add(segment_url)
                        path = folder / f'{len(paths):06}.ts'
                        with ydl.urlopen(segment_url) as response, path.open('wb') as output:
                            while chunk := response.read(1024*1024):
                                size += len(chunk)
                                if size > self.settings.max_source_bytes:
                                    raise IngestionError('Capture exceeds the configured size limit')
                                output.write(chunk)
                        paths.append(path)
                        total += duration
                        progress(min(95, round(total / seconds * 95)))
                        if total >= seconds or stopped():
                            break
                    if total < seconds and not stopped():
                        time.sleep(2)
                if not paths:
                    raise IngestionError('Capture ended before any media was received')
                manifest = folder / 'segments.txt'
                manifest.write_text('\n'.join(f"file '{path.name}'" for path in paths) + '\n')
                _run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'concat', '-safe', '1',
                      '-i', str(manifest), '-t', str(seconds), '-c:v', 'libx264', '-preset', 'veryfast',
                      '-c:a', 'aac', '-movflags', '+faststart', str(destination)])
                return {**probe_video(destination), 'youtube_id': video_id, 'url': canonical,
                        'title': str(info.get('title') or video_id)[:500] + ' · Live capture',
                        'thumbnail': f'https://i.ytimg.com/vi/{video_id}/hqdefault.jpg', 'live_status': 'captured'}
        except IngestionError:
            destination.unlink(missing_ok=True)
            raise
        except Exception:
            destination.unlink(missing_ok=True)
            raise IngestionError('Livestream capture failed or is restricted; no access restrictions are bypassed') from None
        finally:
            import shutil
            shutil.rmtree(folder, ignore_errors=True)
