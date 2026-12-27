"""Minimal adapter for a configurable Chat Completions compatible service."""
import json
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, build_opener, HTTPRedirectHandler

from clipper.config import Settings


class LLMError(RuntimeError):
    """Safe error text suitable for displaying to the user."""


class CompletionProvider(Protocol):
    def complete(self, messages: list[dict[str, str]]) -> str: ...


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward provider credentials through redirects.
        return None


class CompatibleProvider:
    def __init__(self, settings: Settings):
        parsed = urlparse(settings.llm_base_url)
        if not settings.llm_model or parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise LLMError("Set CLIPPER_LLM_BASE_URL and CLIPPER_LLM_MODEL before generating highlights")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise LLMError("LLM base URL must not include credentials, query parameters, or fragments")
        if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise LLMError("Use HTTPS for remote LLM providers")
        self.settings = settings

    def complete(self, messages: list[dict[str, str]]) -> str:
        headers = {"Content-Type": "application/json"}
        if self.settings.llm_api_key:
            headers["Authorization"] = f"Bearer {self.settings.llm_api_key}"
        request = Request(self.settings.llm_base_url.rstrip("/") + "/chat/completions",
                          data=json.dumps({"model": self.settings.llm_model,
                                           "messages": messages,
                                           "response_format": {"type": "json_object"}}).encode(),
                          headers=headers, method="POST")
        try:
            with build_opener(NoRedirect()).open(request, timeout=self.settings.llm_timeout_seconds) as response:
                body = response.read(2_000_001)
            if len(body) > 2_000_000:
                raise LLMError("LLM response exceeded the size limit")
            data = json.loads(body)
            content = data["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise ValueError("Missing text")
            return content
        except HTTPError as exc:
            raise LLMError(f"LLM provider returned HTTP {exc.code}; check provider configuration") from None
        except (URLError, TimeoutError, OSError):
            raise LLMError("Could not reach the LLM provider within the configured timeout") from None
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMError("LLM provider returned an invalid response") from None
