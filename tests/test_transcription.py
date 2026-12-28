import json
import wave
import pytest
from clipper.services.transcription import from_json3, validate_transcript


def test_whisper_can_decode_extracted_wav(tmp_path):
    # Exercise the installed Whisper/PyAV integration without downloading a model.
    from faster_whisper.audio import decode_audio

    path = tmp_path / 'audio.wav'
    with wave.open(str(path), 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b'\x00\x00' * 16000)
    samples = decode_audio(str(path))
    assert samples.shape == (16000,)
    assert (samples == 0).all()


def test_reuse_genuine_word_timestamps(tmp_path):
    path = tmp_path / 'video.en.json3'
    path.write_text(json.dumps({'events': [{'tStartMs': 0, 'dDurationMs': 1000,
         'segs': [{'utf8': 'Hello'}, {'utf8': 'world', 'tOffsetMs': 500}]}]}))
    result = from_json3(path, 2)
    assert result['segments'][0]['words'][1]['start'] == .5
    assert result['language'] == 'en'
    path.write_text(json.dumps({'events': [{'tStartMs': 0, 'dDurationMs': 1000,
         'segs': [{'utf8': 'Sentence without real word timestamps'}]}]}))
    assert from_json3(path, 2) is None


def test_reject_words_outside_segment():
    with pytest.raises(ValueError):
        validate_transcript({'segments': [{'start': 0, 'end': 1, 'text': 'bad',
            'words': [{'start': 2, 'end': 3, 'text': 'bad'}]}]}, 3)
