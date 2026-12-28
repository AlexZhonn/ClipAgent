import json
from unittest.mock import patch
import pytest
from clipper.services.advanced import translate_captions, assign_speakers
from clipper.services.llm import LLMError
from clipper.services.network import validate_remote
from clipper.services.highlight import HighlightOptions, generate_highlights
from test_highlights import FakeProvider, TRANSCRIPT


def test_translation_preserves_timing_and_drops_fake_word_alignment():
    source = {'language': 'en', 'segments': [{'start': 2, 'end': 4, 'text': 'Hello', 'words': [{'start': 2, 'end': 4, 'text': 'Hello'}]}]}
    provider = FakeProvider(raw=json.dumps({'translations': [{'id': 0, 'text': 'Hola'}]}))
    result = translate_captions(source, 'Spanish', provider)
    assert result['segments'][0] == {'start': 2, 'end': 4, 'text': 'Hola', 'words': []}
    with pytest.raises(LLMError):
        translate_captions(source, 'Spanish', FakeProvider(raw='{"translations": []}'))


def test_speaker_assignment_uses_maximum_overlap():
    transcript = {'segments': [{'start': 0, 'end': 3, 'text': 'Hi', 'words': [{'start': 0, 'end': 1, 'text': 'Hi'}]}]}
    result = assign_speakers(transcript, [(0,1,'speaker_0'), (1,3,'speaker_1')])
    assert result['segments'][0]['speaker'] == 'speaker_1'
    assert result['segments'][0]['words'][0]['speaker'] == 'speaker_0'


def test_configurable_scoring_filters():
    result = generate_highlights(TRANSCRIPT, 120, HighlightOptions(minimum_score=90), FakeProvider())
    assert result['highlights'] == []


@pytest.mark.parametrize('url', ['https://localhost/', 'https://evil.com/', 'http://www.youtube.com/', 'file:///etc/passwd', 'https://www.youtube.com@evil.com/', 'https://www.youtube.com:8443/'])
def test_network_rejects_non_youtube_destinations(url):
    with pytest.raises(ValueError):
        validate_remote(url)


def test_network_rejects_private_dns():
    with patch('clipper.services.network.socket.getaddrinfo', return_value=[(2,1,6,'',('127.0.0.1',443))]):
        with pytest.raises(ValueError):
            validate_remote('https://www.youtube.com/watch?v=abcdefghijk')


def test_live_playlist_rejects_protection_and_parses_durations():
    from clipper.services.live import playlist_segments
    from clipper.services.youtube import IngestionError
    with pytest.raises(IngestionError):
        playlist_segments('#EXTM3U\n#EXT-X-KEY:METHOD=AES-128\n', 'https://example.com/a.m3u8')
    assert playlist_segments('#EXTM3U\n#EXTINF:5.0,\na.ts\n', 'https://example.com/live/a.m3u8') == [('https://example.com/live/a.ts', 5.0)]


def test_ytdlp_uses_guarded_transport_only():
    from clipper.services.network import YouTubeDL, GuardedUrllibRH, DestinationGuard
    with YouTubeDL({'quiet': True, 'cachedir': False, 'proxy': ''}) as downloader:
        handlers = list(downloader._request_director.handlers.values())
        assert len(handlers) == 1
        assert isinstance(handlers[0], GuardedUrllibRH)
        opener = handlers[0]._create_instance({}, downloader.cookiejar)
        assert any(isinstance(handler, DestinationGuard) for handler in opener.handlers)
