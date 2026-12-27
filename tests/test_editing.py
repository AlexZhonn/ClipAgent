from pathlib import Path
import pytest
from clipper.services.editing import TrimRequest, clip_transcript, speech_ranges, grounded_pov, render_clip
from clipper.services.media import probe_video
from clipper.services.transcription import validate_transcript, from_json3
from test_phase1 import make_video, fake_transcriber
from clipper.config import Settings


def test_render_portrait_and_captions(tmp_path):
    source = tmp_path / 'source.mp4'
    make_video(source)
    transcript = {'language': 'en', 'segments': [{'start': .2, 'end': 1.2, 'text': 'Hello world',
        'words': [{'start': .2, 'end': .6, 'text': 'Hello'}, {'start': .7, 'end': 1.2, 'text': 'world'}]}]}
    target = tmp_path / 'clip.mp4'
    info = render_clip(source, target, transcript, TrimRequest(start_time=0, end_time=1.5, aspect='portrait', pov_text='Hello world'))
    assert info['width'] == 1080 and info['height'] == 1920
    assert info['framing'] == 'fit'
    assert 'Hello world' in target.with_suffix('.srt').read_text()
    assert abs(probe_video(target)['duration'] - 1.5) < .1


def test_cut_timestamps_and_grounding():
    transcript = {'segments': [{'start': 10, 'end': 12, 'text': 'Real quote',
        'words': [{'start': 10, 'end': 10.5, 'text': 'Real'}, {'start': 11.5, 'end': 12, 'text': 'quote'}]}]}
    assert grounded_pov('Real quote', transcript, 10, 12)
    assert not grounded_pov('Fake quote', transcript, 10, 12)
    assert not grounded_pov('Real quote', transcript, 10.1, 12)
    ranges = speech_ranges(transcript, 10, 12)
    assert len(ranges) == 2
    clipped = clip_transcript(transcript, ranges)
    assert clipped['segments'][1]['words'][0]['start'] < 1
    with pytest.raises(ValueError):
        validate_transcript({'segments': [{'start': 0, 'end': float('nan'), 'text': 'bad'}]}, 10)
