"""Constrain yt-dlp, including redirects, to public YouTube infrastructure."""
import ipaddress
import socket
from urllib.parse import urlsplit
from urllib.request import BaseHandler

from yt_dlp import YoutubeDL
from yt_dlp.networking._urllib import UrllibRH


def validate_remote(url: str) -> None:
    parsed = urlsplit(url)
    host = parsed.hostname or ''
    allowed = host in {'youtubei.googleapis.com', 'www.google.com'} or any(
        host == suffix or host.endswith('.' + suffix) for suffix in ('youtube.com', 'googlevideo.com', 'ytimg.com'))
    if parsed.scheme != 'https' or not allowed or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError('Network destination is not allowed')
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
        raise ValueError('Network destination must resolve to public addresses')


class DestinationGuard(BaseHandler):
    handler_order = 100

    def https_request(self, request):
        validate_remote(request.full_url)
        return request

    http_request = https_request


class GuardedUrllibRH(UrllibRH):
    _SUPPORTED_URL_SCHEMES = ('https',)

    def _create_instance(self, proxies, cookiejar, legacy_ssl_support=None):
        # Environment proxy configuration cannot redirect ingestion into an internal service.
        opener = super()._create_instance({}, cookiejar, legacy_ssl_support)
        opener.add_handler(DestinationGuard())
        return opener


class YouTubeDL(YoutubeDL):
    def build_request_director(self, handlers, preferences=None):
        return super().build_request_director([GuardedUrllibRH], preferences=[])
