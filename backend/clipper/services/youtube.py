"""YouTube-only ingestion. No cookies, credentials, DRM or geo restriction workarounds."""
import math
import re
from pathlib import Path
from typing import Callable, Any
from urllib.parse import parse_qs, urlsplit

from clipper.config import Settings
from clipper.services.media import MediaError, probe_video


class IngestionError(ValueError):
    pass


def youtube_url(value: str) -> tuple[str, str]:
    try:
        url = urlsplit(value.strip())
        if url.scheme != 'https' or url.username or url.password or url.port not in (None, 443):
            raise ValueError()
        if url.hostname == 'youtu.be':
            video_id = url.path.removeprefix('/')
        elif url.hostname in {'youtube.com', 'www.youtube.com', 'm.youtube.com'}:
            if url.path == '/watch':
                values = parse_qs(url.query).get('v', [])
                video_id = values[0] if len(values) == 1 else ''
            elif re.fullmatch(r'/(shorts|live|embed)/[A-Za-z0-9_-]{11}', url.path):
                video_id = url.path.split('/')[-1]
            else:
                raise ValueError()
        else:
            raise ValueError()
        if not re.fullmatch(r'[A-Za-z0-9_-]{11}', video_id):
            raise ValueError()
    except (ValueError, TypeError):
        raise IngestionError('Enter a single HTTPS YouTube video URL (watch, shorts, live or youtu.be)') from None
    # Never pass user query strings, hosts, playlists or fragments to an extractor.
    return video_id, f'https://www.youtube.com/watch?v={video_id}'


def validate_metadata(info: dict, settings: Settings) -> dict:
    if info.get('_type', 'video') != 'video':
        raise IngestionError('Playlists and channels are not supported')
    if info.get('is_live') or info.get('live_status') in {'is_live', 'is_upcoming', 'post_live'}:
        raise IngestionError('This recording is not complete yet; try again after YouTube finishes processing it')
    if info.get('availability') not in (None, 'public', 'unlisted') or info.get('age_limit', 0) > 0:
        raise IngestionError('Private, age-restricted, paid or otherwise restricted videos are unsupported')
    if info.get('has_drm'):
        raise IngestionError('Protected media cannot be processed')
    duration = info.get('duration')
    if not isinstance(duration, (int, float)) or not math.isfinite(duration) or not 0 < duration <= settings.max_duration_seconds:
        raise IngestionError(f'Video must have a known duration of at most {settings.max_duration_seconds} seconds')
    video_id, canonical = youtube_url(f"https://youtu.be/{info.get('id', '')}")
    return {'youtube_id': video_id, 'url': canonical, 'title': str(info.get('title') or video_id)[:500],
            'duration': duration, 'thumbnail': f'https://i.ytimg.com/vi/{video_id}/hqdefault.jpg',
            'width': info.get('width') or 0, 'height': info.get('height') or 0,
            'channel': str(info.get('channel') or '')[:300], 'live_status': info.get('live_status', 'not_live')}


class QuietLogger:
    def debug(self, *args): pass
    def warning(self, *args): pass
    def error(self, *args): pass


class YouTubeSource:
    def __init__(self, settings: Settings):
        self.settings = settings

    def _options(self) -> dict:
        return {'quiet': True, 'logger': QuietLogger(), 'noplaylist': True, 'cachedir': False,
                'socket_timeout': 30, 'retries': 2, 'fragment_retries': 2,
                'geo_bypass': False, 'allow_unplayable_formats': False,
                'usenetrc': False, 'cookiefile': None, 'cookiesfrombrowser': None,
                'extractor_args': {'youtube': {'skip': ['hls', 'dash']}},
                'allowed_extractors': ['youtube']}

    def metadata(self, url: str) -> dict:
        from clipper.services.network import YouTubeDL as YoutubeDL
        requested_id, canonical = youtube_url(url)
        try:
            with YoutubeDL(self._options()) as ydl:
                info = ydl.extract_info(canonical, download=False)
            result = validate_metadata(info or {}, self.settings)
            if result['youtube_id'] != requested_id:
                raise IngestionError('YouTube returned a different video than requested')
            return result
        except IngestionError:
            raise
        except Exception:
            raise IngestionError('YouTube metadata is unavailable. The video may be private, restricted, removed, or temporarily unreachable.') from None

    def download(self, url: str, destination: Path, progress: Callable[[int], None]) -> dict[str, Any]:
        from clipper.services.network import YouTubeDL as YoutubeDL
        requested_id, canonical = youtube_url(url)
        destination.parent.mkdir(parents=True, exist_ok=True)

        received = {}
        last_progress = -1

        def hook(data: dict) -> None:
            nonlocal last_progress
            downloaded = data.get('downloaded_bytes', 0)
            received[data.get('filename', 'source')] = downloaded
            if sum(received.values()) > self.settings.max_source_bytes:
                raise IngestionError('Source exceeds the configured size limit')
            total = data.get('total_bytes') or data.get('total_bytes_estimate')
            if total:
                value = min(40, 5 + int(35 * downloaded / total))
                if value > last_progress:
                    progress(value)
                    last_progress = value

        def permitted(info: dict, *, incomplete=False):
            if not incomplete:
                validate_metadata(info, self.settings)
            return None

        options = {**self._options(), 'outtmpl': str(destination.with_suffix('.%(ext)s')),
                   'format': 'bestvideo[ext=mp4][height<=1080][protocol=https]+bestaudio[ext=m4a][protocol=https]/best[ext=mp4][height<=1080][protocol=https]',
                   'merge_output_format': 'mp4',
                   'max_filesize': self.settings.max_source_bytes, 'progress_hooks': [hook],
                   'match_filter': permitted, 'overwrites': True,
                   'writesubtitles': True, 'subtitlesformat': 'json3', 'subtitleslangs': ['en']}
        try:
            with YoutubeDL(options) as ydl:
                info = ydl.extract_info(canonical, download=True)
                metadata = validate_metadata(info or {}, self.settings)
                if metadata['youtube_id'] != requested_id:
                    raise IngestionError('YouTube returned a different video than requested')
                path = Path(ydl.prepare_filename(info))
            if not path.is_file() or path.stat().st_size > self.settings.max_source_bytes:
                raise IngestionError('YouTube did not provide a source within the size limit')
            if path != destination:
                path.replace(destination)
            metadata.update(probe_video(destination))
            if metadata['duration'] > self.settings.max_duration_seconds:
                raise IngestionError('Source exceeds the configured duration limit')
            return metadata
        except (IngestionError, MediaError):
            raise
        except Exception:
            raise IngestionError('Media retrieval failed. Only publicly accessible, permitted recordings are supported; download restrictions are not bypassed.') from None
        finally:
            for partial in destination.parent.glob(destination.stem + '.*'):
                if partial != destination and partial.suffix != '.json3':
                    partial.unlink(missing_ok=True)
