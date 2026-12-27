import pytest
from clipper.config import Settings
from clipper.services.youtube import youtube_url, validate_metadata, IngestionError


@pytest.mark.parametrize('url', ['https://youtu.be/abcdefghijk?t=10', 'https://www.youtube.com/watch?v=abcdefghijk&list=ignore', 'https://m.youtube.com/shorts/abcdefghijk', 'https://youtube.com/live/abcdefghijk'])
def test_canonical_url(url):
    assert youtube_url(url) == ('abcdefghijk', 'https://www.youtube.com/watch?v=abcdefghijk')


@pytest.mark.parametrize('updates', [{'is_live': True}, {'live_status': 'post_live'}, {'availability': 'private'}, {'has_drm': True}, {'age_limit': 18}, {'duration': float('nan')}, {'duration': 999999}, {'_type': 'playlist'}])
def test_restrictions(tmp_path, updates):
    with pytest.raises(IngestionError):
        validate_metadata({'id': 'abcdefghijk', 'duration': 30, **updates}, Settings(tmp_path))
