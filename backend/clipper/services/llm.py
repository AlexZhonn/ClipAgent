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
    def complete(self, messages: list[dict[str, str]], *, schema: dict | None = None) -> str: ...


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
        # Ollama's native API reliably separates structured output from thinking.
        # Restrict this routing to its standard local endpoint; other compatible
        # providers retain their existing request format.
        self.ollama = (parsed.hostname in {'localhost', '127.0.0.1', '::1'}
                       and parsed.port == 11434 and parsed.path.rstrip('/') == '/v1')

    def complete(self, messages: list[dict[str, str]], *, schema: dict | None = None) -> str:
        headers = {"Content-Type": "application/json"}
        if self.settings.llm_api_key:
            headers["Authorization"] = f"Bearer {self.settings.llm_api_key}"
        base = self.settings.llm_base_url.rstrip('/')
        payload = {"model": self.settings.llm_model, "messages": messages}
        if self.ollama:
            url = base.removesuffix('/v1') + '/api/chat'
            payload.update(format=schema if schema is not None else 'json', think=False, stream=False)
        else:
            url = base + '/chat/completions'
            payload['response_format'] = {"type": "json_object"}
        request = Request(url, data=json.dumps(payload).encode(),
                          headers=headers, method="POST")
        try:
            with build_opener(NoRedirect()).open(request, timeout=self.settings.llm_timeout_seconds) as response:
                body = response.read(2_000_001)
            if len(body) > 2_000_000:
                raise LLMError("LLM response exceeded the size limit")
            data = json.loads(body)
            if self.ollama:
                content = data['message']['content']
                finish_reason = data.get('done_reason')
            else:
                choice = data['choices'][0]
                content = choice['message']['content']
                finish_reason = choice.get('finish_reason')
            if finish_reason == 'length':
                raise LLMError('LLM response was truncated before completion; reduce the requested clip count or increase the model output limit')
            if not isinstance(content, str):
                raise ValueError("Missing text")
            if not content.strip():
                raise LLMError('LLM returned no final answer; check the model thinking and output-limit settings')
            return content
        except HTTPError as exc:
            raise LLMError(f"LLM provider returned HTTP {exc.code}; check provider configuration") from None
        except (URLError, TimeoutError, OSError):
            raise LLMError("Could not reach the LLM provider within the configured timeout") from None
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMError("LLM provider returned an invalid response") from None
