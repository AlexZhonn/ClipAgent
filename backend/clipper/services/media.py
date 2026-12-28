import json
import math
import subprocess
from pathlib import Path
from typing import Any


class MediaError(ValueError):
    pass


def _run(args: list[str]) -> None:
    try:
        # Media workers must never read the server's terminal (SIGTTIN can stop
        # the entire backend process group when launched in the background).
        subprocess.run(args, stdin=subprocess.DEVNULL, check=True, capture_output=True, text=True, timeout=3600)
    except subprocess.TimeoutExpired as exc:
        raise MediaError("Media processing exceeded the time limit") from exc
    except FileNotFoundError as exc:
        raise MediaError(f"Required executable is missing: {args[0]}") from exc
    except subprocess.CalledProcessError as exc:
        raise MediaError((exc.stderr or "FFmpeg failed")[-2000:]) from exc


def probe_video(path: Path) -> dict[str, Any]:
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
            check=True, capture_output=True, text=True, timeout=60,
        )
        data = json.loads(result.stdout)
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        raise MediaError("Unable to read video metadata") from exc
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    audio = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not video or not audio:
        raise MediaError("Video must contain both video and audio streams")
    try:
        duration = float(data["format"]["duration"])
        width, height = int(video["width"]), int(video["height"])
    except (KeyError, TypeError, ValueError) as exc:
        raise MediaError("Video has incomplete metadata") from exc
    if not math.isfinite(duration) or duration <= 0 or width <= 0 or height <= 0:
        raise MediaError("Video metadata is invalid")
    return {"duration": duration, "width": width, "height": height,
            "video_codec": video.get("codec_name"), "audio_codec": audio.get("codec_name")}


def extract_audio(source: Path, destination: Path) -> None:
    _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source),
          "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(destination)])


def export_segment(source: Path, destination: Path, start: float, end: float) -> None:
    _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{start:.3f}",
          "-i", str(source), "-t", f"{end-start:.3f}", "-map", "0:v:0", "-map", "0:a:0",
          "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
          "-c:a", "aac", "-movflags", "+faststart", str(destination)])
