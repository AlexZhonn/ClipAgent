from pathlib import Path
from typing import Any

from clipper.config import Settings


def transcribe(audio_path: Path, settings: Settings) -> dict[str, Any]:
    # Import lazily so metadata and export endpoints do not load the model.
    from faster_whisper import WhisperModel

    model = WhisperModel(settings.whisper_model, device=settings.whisper_device,
                         compute_type=settings.whisper_compute_type)
    segments, info = model.transcribe(str(audio_path), word_timestamps=True, vad_filter=True)
    output: list[dict[str, Any]] = []
    for segment in segments:
        output.append({
            "start": segment.start, "end": segment.end, "text": segment.text,
            "words": [{"start": word.start, "end": word.end, "text": word.word,
                       "probability": word.probability} for word in (segment.words or [])],
        })
    return {"language": info.language, "segments": output}



def validate_transcript(transcript: dict, duration: float) -> dict:
    """Reject corrupt timestamps before rendering or sending text to a provider."""
    import math
    if not isinstance(transcript, dict) or not isinstance(transcript.get('segments'), list):
        raise ValueError('Transcriber returned invalid segments')
    previous = 0.0
    for segment in transcript['segments']:
        start, end = float(segment['start']), float(segment['end'])
        if not (math.isfinite(start) and math.isfinite(end) and previous <= start < end <= duration + 0.25):
            raise ValueError('Transcript timestamps are outside the source')
        if not isinstance(segment.get('text'), str):
            raise ValueError('Transcript text must be a string')
        previous = start
        word_end = start
        for word in segment.get('words', []):
            left, right = float(word['start']), float(word['end'])
            if not (math.isfinite(left) and math.isfinite(right) and word_end - 0.02 <= left <= right <= end + 0.02):
                raise ValueError('Invalid word timestamps')
            if not isinstance(word.get('text'), str):
                raise ValueError('Invalid word text')
            word_end = right
    return transcript


def from_json3(path: Path, duration: float) -> dict | None:
    """Reuse captions only when the provider supplies genuine per-word offsets."""
    import json
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        segments = []
        for event in data.get('events', []):
            parts = [part for part in event.get('segs', []) if part.get('utf8', '').strip()]
            if not parts:
                continue
            if len(parts) > 1 and not all('tOffsetMs' in part for part in parts[1:]):
                return None
            # A whole sentence without offsets is not a word-level transcript.
            if any(len(part['utf8'].split()) > 1 for part in parts):
                return None
            start = event['tStartMs'] / 1000
            end = min(duration, start + event['dDurationMs'] / 1000)
            words = []
            for index, part in enumerate(parts):
                left = start + part.get('tOffsetMs', 0) / 1000
                right = start + parts[index + 1]['tOffsetMs'] / 1000 if index + 1 < len(parts) else end
                if right > left:
                    words.append({'start': left, 'end': right, 'text': part['utf8'].strip()})
            if words:
                segments.append({'start': start, 'end': end, 'text': ' '.join(word['text'] for word in words), 'words': words})
        if not segments:
            return None
        return validate_transcript({'language': path.suffixes[-2].lstrip('.'), 'segments': segments,
                                    'source': 'youtube_captions'}, duration)
    except (ValueError, KeyError, TypeError, OSError):
        return None
