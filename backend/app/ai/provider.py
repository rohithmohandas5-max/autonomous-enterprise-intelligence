"""LLM provider abstraction. Gemini is the default implementation (REST ``generateContent``, no SDK).

Providers only turn a prompt into JSON text. They are never given database access, tools or
the ability to run commands; everything they return is validated before use.

The API key is sent only in the ``x-goog-api-key`` header. It never appears in URLs, logs,
exceptions or responses. Requests are never retried automatically here: rate limits and outages
are raised as typed errors so ``app.ai.usage`` can apply a cooldown instead of a retry loop.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.core.config import Settings

log = logging.getLogger(__name__)


class ProviderNotConfiguredError(RuntimeError):
    """No API key is configured; the analyst cannot answer natural-language questions."""


class ProviderError(RuntimeError):
    """The provider call failed (network, malformed output, bad request). Message is safe to show."""

    def __init__(self, message: str, http_status: int | None = None):
        super().__init__(message)
        self.http_status = http_status


class ProviderRateLimitedError(ProviderError):
    """HTTP 429 RESOURCE_EXHAUSTED. ``retry_after_s`` comes from the response when it gives one."""

    def __init__(self, message: str, retry_after_s: float | None, daily: bool):
        super().__init__(message, 429)
        self.retry_after_s = retry_after_s
        self.daily = daily


class ProviderUnavailableError(ProviderError):
    """HTTP 503 / 5xx / timeout: the provider is temporarily unavailable."""

    def __init__(self, message: str, http_status: int | None, retry_after_s: float | None = None):
        super().__init__(message, http_status)
        self.retry_after_s = retry_after_s


@dataclass
class TokenUsage:
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    thought_tokens: int | None = None
    total_tokens: int | None = None
    estimated: bool = False


class LLMProvider(Protocol):
    name: str
    model: str

    def generate_json(self, system: str, prompt: str, response_schema: dict | None = None) -> dict: ...


_DURATION = re.compile(r"^\s*(\d+(?:\.\d+)?)s\s*$")


def _retry_after(resp: httpx.Response, error: dict) -> float | None:
    """Seconds to wait, from google.rpc.RetryInfo.retryDelay ("37s") or the Retry-After header."""
    for detail in error.get("details") or []:
        if isinstance(detail, dict) and str(detail.get("@type", "")).endswith("RetryInfo"):
            m = _DURATION.match(str(detail.get("retryDelay", "")))
            if m:
                return min(float(m.group(1)), 86400 * 7)
    header = resp.headers.get("retry-after")
    if header:
        try:
            import math
            delay = float(header)
            if math.isfinite(delay) and 0 <= delay <= 86400 * 7:
                return delay
        except ValueError:
            from datetime import UTC, datetime
            from email.utils import parsedate_to_datetime
            try:
                delay = (parsedate_to_datetime(header) - datetime.now(UTC)).total_seconds()
                return max(0.0, min(delay, 86400 * 7))
            except (TypeError, ValueError, OverflowError):
                return None
    return None


def _is_daily_quota(error: dict) -> bool:
    blob = json.dumps(error.get("details") or []) + " " + str(error.get("message", ""))
    return bool(re.search(r"per ?day|PerDay|requests_per_day|RPD", blob, re.IGNORECASE))


def _usage(data: dict) -> TokenUsage:
    meta = data.get("usageMetadata") or {}
    return TokenUsage(meta.get("promptTokenCount"), meta.get("candidatesTokenCount"),
                      meta.get("thoughtsTokenCount"), meta.get("totalTokenCount"))


def _answer_text(data: dict) -> str:
    """The JSON text of the first candidate, skipping thought-summary parts."""
    parts = data["candidates"][0]["content"]["parts"]
    texts = [p["text"] for p in parts if isinstance(p, dict) and "text" in p and not p.get("thought")]
    if not texts:
        raise KeyError("no text part")
    return "".join(texts)


class GeminiProvider:
    name = "gemini"
    endpoint = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    def __init__(self, api_key: str, model: str, timeout_s: float = 45.0, max_output_tokens: int = 2048,
                 client: httpx.Client | None = None, base_url: str | None = None):
        if not api_key:
            raise ProviderNotConfiguredError("GEMINI_API_KEY is not set")
        self._key = api_key
        if base_url:
            self.endpoint = base_url.rstrip("/") + "/v1beta/models/{model}:generateContent"
        self.model = model
        self.max_output_tokens = max_output_tokens
        self._client = client or httpx.Client(timeout=timeout_s)
        self.last_usage: TokenUsage | None = None

    def __repr__(self) -> str:  # never include the key
        return f"GeminiProvider(model={self.model!r})"

    def generate_json(self, system: str, prompt: str, response_schema: dict | None = None, *, timeout: float | None = None) -> dict:
        self.last_usage = None
        # Temperature is left at the model default: Gemini 3.x guidance is not to override it.
        body: dict = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json",
                                 "maxOutputTokens": self.max_output_tokens},
        }
        if response_schema:
            body["generationConfig"]["responseSchema"] = response_schema
        try:
            resp = self._client.post(self.endpoint.format(model=self.model), json=body, timeout=timeout if timeout is not None else self._client.timeout,
                                     headers={"x-goog-api-key": self._key})
        except httpx.TimeoutException as exc:
            raise ProviderUnavailableError("The Gemini API did not respond in time", None) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(f"Could not reach the Gemini API ({type(exc).__name__})", None) from exc
        if resp.status_code != 200:
            # Provider messages may echo sensitive prompt or credential material.
            try:
                error = resp.json().get("error", {}) or {}
            except ValueError:
                error = {}
            if resp.status_code == 429:
                raise ProviderRateLimitedError("Gemini API rate limit or quota reached (HTTP 429).",
                                               _retry_after(resp, error), _is_daily_quota(error))
            if resp.status_code in (500, 502, 503, 504):
                raise ProviderUnavailableError(f"Gemini API temporarily unavailable (HTTP {resp.status_code}).",
                                               resp.status_code, _retry_after(resp, error))
            raise ProviderError(f"Gemini API returned HTTP {resp.status_code}.", resp.status_code)
        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderError("Gemini returned a response that was not JSON", 200) from exc
        self.last_usage = _usage(data)
        try:
            return json.loads(_answer_text(data))
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            reason = (data.get("candidates") or [{}])[0].get("finishReason") if isinstance(data, dict) else None
            raise ProviderError("Gemini returned a response that was not valid JSON"
                                + (f" (finish reason {reason})" if reason else ""), 200) from exc


_shared_client: httpx.Client | None = None


def _client(timeout_s: float) -> httpx.Client:
    """One pooled HTTP client per process (keep-alive to the API, bounded connections)."""
    global _shared_client
    if _shared_client is None or _shared_client.timeout.read != timeout_s:
        _shared_client = httpx.Client(timeout=timeout_s, limits=httpx.Limits(max_connections=20,
                                                                            max_keepalive_connections=10))
    return _shared_client


def get_provider(settings: Settings) -> LLMProvider:
    if not settings.gemini_configured:
        raise ProviderNotConfiguredError(
            "The AI analyst needs a Gemini API key. Set GEMINI_API_KEY in the backend environment (.env) and "
            "restart the API. Optionally set GEMINI_MODEL (default gemini-3.5-flash-lite). The SQL workbench, KPI "
            "dashboards and all other features work without a key."
        )
    assert settings.gemini_api_key is not None
    return GeminiProvider(settings.gemini_api_key.get_secret_value(), settings.gemini_model,
                          timeout_s=settings.gemini_timeout_seconds, client=_client(settings.gemini_timeout_seconds),
                          max_output_tokens=settings.gemini_max_output_tokens, base_url=settings.gemini_base_url)
