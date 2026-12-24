"""Provider-independent model interface: one prompt in, one JSON document out.

Providers get no tools and no database access. Whatever they return is validated by the
investigator before anyone sees it.
"""
from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx


class ProviderError(Exception):
    pass


@dataclass
class AIConfig:
    provider: str = "none"
    model: str = ""
    base_url: str = ""
    api_key: str = ""
    timeout_s: float = 90
    max_attempts: int = 2


class Provider(ABC):
    def __init__(self, cfg: AIConfig):
        self.cfg = cfg

    @abstractmethod
    def generate(self, system: str, user: str, schema: dict) -> str: ...

    def probe(self) -> str:
        """Ask one tiny question through the same path an investigation uses, and time it."""
        begun = time.monotonic()
        parse_json(self.generate("Answer in JSON only.", 'Reply with {"ok": true}.', PROBE))
        return f"{self.cfg.model or 'The model'} answered a test question in {time.monotonic() - begun:.1f} s."

    @abstractmethod
    def check(self) -> str:
        """Raise ProviderError if unusable, otherwise describe what answered."""


CONNECT_S = 8
PROBE = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}


def _reason(response: httpx.Response) -> str:
    """The service's own explanation, if it gave one. It is shown to administrators as plain text."""
    try:
        err = response.json().get("error")
        text = err.get("message") if isinstance(err, dict) else err
    except (ValueError, AttributeError):
        text = None
    return f" It said: {' '.join(text.split())[:240]}" if isinstance(text, str) and text.strip() else ""


def _http(method: str, url: str, timeout: float, **kw):
    """One request. Being unable to connect and being slow to answer need different fixes, so they read differently."""
    where = httpx.URL(url)
    server = f"{where.host}:{where.port or (443 if where.scheme == 'https' else 80)}"
    try:
        r = httpx.request(method, url, timeout=httpx.Timeout(timeout, connect=min(CONNECT_S, timeout)), **kw)
        r.raise_for_status()
        return r.json()
    except (httpx.ConnectTimeout, httpx.ConnectError) as exc:
        hint = (" If this app runs in Docker, use host.docker.internal instead of localhost."
                if where.host in ("localhost", "127.0.0.1", "::1") else "")
        raise ProviderError(f"Cannot connect to the model service at {server}. Check that it is running, that the address is right "
                            f"and that a firewall is not blocking it.{hint}") from exc
    except httpx.TimeoutException as exc:
        raise ProviderError(f"Connected to {server}, but the model did not finish within the time limit of {timeout:g} s. "
                            "Raise the limit or choose a smaller or faster model.") from exc
    except httpx.HTTPStatusError as exc:
        raise ProviderError(f"The model service returned HTTP {exc.response.status_code}.{_reason(exc.response)}") from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise ProviderError(f"Cannot use the model service: {exc or type(exc).__name__}") from exc


class Ollama(Provider):
    @property
    def base(self) -> str:
        return (self.cfg.base_url or "http://localhost:11434").rstrip("/")

    def generate(self, system, user, schema):
        body = {"model": self.cfg.model, "stream": False, "think": False, "format": schema, "keep_alive": "30m",
                "options": {"temperature": 0, "num_ctx": 16384, "num_predict": 3000},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        data = _http("POST", f"{self.base}/api/chat", self.cfg.timeout_s, json=body)
        return data.get("message", {}).get("content", "")

    def check(self):
        names = [m["name"] for m in _http("GET", f"{self.base}/api/tags", 20).get("models", [])]
        if self.cfg.model not in names and f"{self.cfg.model}:latest" not in names:
            raise ProviderError(f"Ollama is running but has no model “{self.cfg.model}”. Run: ollama pull {self.cfg.model}")
        return self.probe()


class OpenAICompatible(Provider):
    """vLLM, LM Studio, llama.cpp server, or any hosted service with the same chat endpoint."""

    @property
    def headers(self):
        return {"Authorization": f"Bearer {self.cfg.api_key}"} if self.cfg.api_key else {}

    def generate(self, system, user, schema):
        body = {"model": self.cfg.model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "response_format": {"type": "json_schema", "json_schema": {"name": "findings", "strict": True, "schema": schema}}}
        data = _http("POST", f"{self.cfg.base_url.rstrip('/')}/chat/completions", self.cfg.timeout_s, json=body,
                     headers=self.headers)
        try:
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError("The model service returned an unexpected response.") from exc

    def check(self):
        data = _http("GET", f"{self.cfg.base_url.rstrip('/')}/models", 20, headers=self.headers)
        ids = [m.get("id") for m in data.get("data", [])]
        if ids and self.cfg.model not in ids:
            raise ProviderError(f"The service is reachable but does not list “{self.cfg.model}”.")
        return self.probe()


class AnthropicProvider(Provider):
    DEFAULT_MODEL = "claude-opus-5-6"

    def _client(self):
        import anthropic
        # Retries are bounded by the investigator, so the SDK must not add its own.
        kwargs = {"timeout": self.cfg.timeout_s, "max_retries": 0}
        if self.cfg.api_key:
            kwargs["api_key"] = self.cfg.api_key
        if self.cfg.base_url:
            kwargs["base_url"] = self.cfg.base_url
        return anthropic.Anthropic(**kwargs)

    def _call(self, fn):
        import anthropic
        try:
            return fn()
        except anthropic.APITimeoutError as exc:
            raise ProviderError("The model did not answer within the time limit.") from exc
        except anthropic.AuthenticationError as exc:
            raise ProviderError("The Anthropic API rejected the credentials.") from exc
        except anthropic.RateLimitError as exc:
            raise ProviderError("The Anthropic API rate limit was reached.") from exc
        except anthropic.APIStatusError as exc:
            raise ProviderError(f"The Anthropic API returned HTTP {exc.status_code}.") from exc
        except anthropic.APIConnectionError as exc:
            raise ProviderError("Cannot reach the Anthropic API.") from exc
        except anthropic.AnthropicError as exc:
            raise ProviderError(f"Anthropic client error: {exc}") from exc

    def generate(self, system, user, schema):
        client = self._client()
        r = self._call(lambda: client.beta.messages.create(
            model=self.cfg.model or self.DEFAULT_MODEL, max_tokens=16000, system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
            # If a safety classifier declines, the API retries on a fallback model in the same call.
            betas=["server-side-fallback-2026-07-01"], fallbacks="default"))
        if r.stop_reason != "end_turn":
            raise ProviderError(f"The model stopped without a usable answer ({r.stop_reason}).")
        return "".join(b.text for b in r.content if b.type == "text")

    def check(self):
        m = self._call(lambda: self._client().with_options(timeout=10).models.retrieve(self.cfg.model or self.DEFAULT_MODEL))
        return f"The Anthropic API is ready with {m.display_name}."


PROVIDERS: dict[str, type[Provider]] = {
    "ollama": Ollama, "openai_compatible": OpenAICompatible, "anthropic": AnthropicProvider,
}


def parse_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0]
    try:
        out = json.loads(text)
    except ValueError as exc:
        raise ProviderError("The model did not return valid JSON.") from exc
    if not isinstance(out, dict):
        raise ProviderError("The model did not return a JSON object.")
    return out
