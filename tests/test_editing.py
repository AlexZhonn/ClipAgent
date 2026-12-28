from pathlib import Path
import pytest
from clipper.services.editing import TrimRequest, clip_transcript, speech_ranges, grounded_pov, render_clip
from clipper.services.media import probe_video
from clipper.services.transcription import validate_transcript, from_json3
from test_phase1 import make_video, fake_transcriber
from clipper.config import Settings


def test_vivid_captions_hold_phrase_between_words_without_false_highlight():
    from clipper.services.editing import caption_cues, EditOptions
    transcript = {'segments': [{'start': 0, 'end': 2, 'text': 'Hello world', 'words': [
        {'start': .2, 'end': .6, 'text': 'Hello'}, {'start': .8, 'end': 1.2, 'text': 'world'}]}]}
    cues = caption_cues(transcript, EditOptions())
    at = lambda t: next((c for c in cues if c[0] <= t < c[1]), None)
    assert at(.4)[2:] == ('Hello world', 0)
    assert at(.7)[2:] == ('Hello world', -1)
    assert at(.9)[2:] == ('Hello world', 1)
    assert at(1.3) is None
    assert caption_cues(transcript, EditOptions(subtitles=False)) == []


def test_untimed_translated_captions_do_not_invent_word_highlights():
    from clipper.services.editing import caption_cues, EditOptions
    transcript = {'segments': [{'start': 1, 'end': 3, 'text': '你好，世界。', 'words': []}]}
    assert caption_cues(transcript, EditOptions()) == [(1, 3, '你好，世界。', -1)]


@pytest.mark.parametrize('width,height', [(1080, 1920), (1920, 1080)])
@pytest.mark.parametrize('text', ['A vivid quote with enough context to tell the whole story. ' * 3,
                                '让每一个精彩瞬间都更生动，让观众看懂你的故事。' * 4])
def test_vivid_long_titles_stay_inside_frame(width, height, text):
    from PIL import Image
    from clipper.services.editing import _draw_text, EditOptions
    frame = Image.new('RGBA', (width, height))
    _draw_text(frame, text, height - 380, EditOptions(font_size=90), role='pov')
    left, top, right, bottom = frame.getbbox()
    assert left > 0 and top > 0 and right < width and bottom < height


def test_vivid_active_word_changes_rendered_frame():
    from PIL import Image, ImageChops
    from clipper.services.editing import _draw_text, EditOptions
    a = Image.new('RGBA', (1080, 1920)); b = a.copy()
    _draw_text(a, 'Make every word count', 1500, EditOptions(), 0)
    _draw_text(b, 'Make every word count', 1500, EditOptions(), 1)
    assert ImageChops.difference(a, b).convert('RGB').getbbox() is not None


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


def test_smart_framing_preserves_multiple_faces(tmp_path):
    from unittest.mock import patch
    from clipper.services.editing import crop_filter, EditOptions
    source = tmp_path / 'source.mp4'
    make_video(source)
    with patch('clipper.services.faces.FaceDetector') as detector:
        detector.return_value.detect.return_value = [(10, 30, 30, 30), (270, 30, 30, 30)]
        _, info = crop_filter(source, 0, 2, EditOptions(aspect='portrait'))
        assert info['faces_detected'] == 2
        assert info['framing'] == 'fit'
        detector.return_value.close.assert_called_once()


def test_silence_removal_renders_remapped_srt(tmp_path):
    source = tmp_path / 'source.mp4'
    make_video(source)
    transcript = {'language': 'en', 'segments': [
        {'start': .2, 'end': .6, 'text': 'First', 'words': [{'start': .2, 'end': .6, 'text': 'First'}]},
        {'start': 2, 'end': 2.4, 'text': 'Second', 'words': [{'start': 2, 'end': 2.4, 'text': 'Second'}]},
    ]}
    target = tmp_path / 'cut.mp4'
    result = render_clip(source, target, transcript, TrimRequest(start_time=0, end_time=3, remove_silence=True))
    assert 1.4 < result['duration'] < 1.7
    srt = target.with_suffix('.srt').read_text()
    assert '00:00:00,900' in srt
    assert '00:00:02,000' not in srt
