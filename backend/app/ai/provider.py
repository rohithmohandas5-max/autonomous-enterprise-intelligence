"""LLM provider abstraction. Gemini is the default implementation (REST API, no SDK dependency).

Providers only turn a prompt into JSON text. They are never given database access, tools or
the ability to run commands; everything they return is validated before use.
"""

from __future__ import annotations

import json
import logging
from typing import Protocol

import httpx

from app.core.config import Settings

log = logging.getLogger(__name__)


class ProviderNotConfiguredError(RuntimeError):
    """No API key is configured; the analyst cannot answer natural-language questions."""


class ProviderError(RuntimeError):
    """The provider call failed (network, quota, malformed output). Message is safe to show."""


class LLMProvider(Protocol):
    name: str
    model: str

    def generate_json(self, system: str, prompt: str, response_schema: dict | None = None) -> dict: ...


class GeminiProvider:
    name = "gemini"
    endpoint = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    def __init__(self, api_key: str, model: str, timeout_s: float = 45.0, client: httpx.Client | None = None):
        if not api_key:
            raise ProviderNotConfiguredError("GEMINI_API_KEY is not set")
        self._key = api_key
        self.model = model
        self._client = client or httpx.Client(timeout=timeout_s)

    def generate_json(self, system: str, prompt: str, response_schema: dict | None = None) -> dict:
        body: dict = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
        }
        if response_schema:
            body["generationConfig"]["responseSchema"] = response_schema
        try:
            resp = self._client.post(self.endpoint.format(model=self.model), json=body,
                                     headers={"x-goog-api-key": self._key})
        except httpx.HTTPError as exc:
            raise ProviderError(f"Could not reach the Gemini API ({type(exc).__name__})") from exc
        if resp.status_code != 200:
            # Never echo the request (it carries the key header); the status and API message are safe.
            try:
                msg = resp.json().get("error", {}).get("message", "")[:200]
            except ValueError:
                msg = ""
            raise ProviderError(f"Gemini API returned HTTP {resp.status_code}. {msg}".strip())
        try:
            data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text)
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            raise ProviderError("Gemini returned a response that was not valid JSON") from exc


def get_provider(settings: Settings) -> LLMProvider:
    if not settings.gemini_configured:
        raise ProviderNotConfiguredError(
            "The AI analyst needs a Gemini API key. Set GEMINI_API_KEY in the backend environment (.env) and "
            "restart the API. Optionally set GEMINI_MODEL (default gemini-2.5-flash). The SQL workbench, KPI "
            "dashboards and all other features work without a key."
        )
    assert settings.gemini_api_key is not None
    return GeminiProvider(settings.gemini_api_key.get_secret_value(), settings.gemini_model)
