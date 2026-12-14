"""Gemini provider behaviour against a mocked HTTP transport (no network, no quota used)."""

import json

import httpx
import pytest

from app.ai.analyst import suggest_library_queries, summarise_result
from app.ai.provider import (
    GeminiProvider,
    ProviderError,
    ProviderRateLimitedError,
    ProviderUnavailableError,
)

KEY = "test-secret-key-not-real-0000"


def _provider(handler, model="gemini-3.5-flash-lite"):
    return GeminiProvider(KEY, model, client=httpx.Client(transport=httpx.MockTransport(handler)))


def _ok(payload: dict, usage: dict | None = None, thought: bool = False) -> httpx.Response:
    parts = [{"text": "thinking...", "thought": True}] if thought else []
    parts.append({"text": json.dumps(payload)})
    body = {"candidates": [{"content": {"parts": parts}, "finishReason": "STOP"}]}
    if usage:
        body["usageMetadata"] = usage
    return httpx.Response(200, json=body)


def test_request_shape_key_in_header_only_and_usage_parsed():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["key"] = req.headers.get("x-goog-api-key")
        seen["body"] = json.loads(req.content)
        return _ok({"a": 1}, {"promptTokenCount": 100, "candidatesTokenCount": 20, "thoughtsTokenCount": 7,
                              "totalTokenCount": 127}, thought=True)

    p = _provider(handler)
    assert p.generate_json("sys", "prompt", {"type": "OBJECT"}) == {"a": 1}
    assert seen["url"].endswith("/v1beta/models/gemini-3.5-flash-lite:generateContent")
    assert KEY not in seen["url"] and seen["key"] == KEY
    gc = seen["body"]["generationConfig"]
    assert gc["responseMimeType"] == "application/json" and gc["responseSchema"] == {"type": "OBJECT"}
    assert "temperature" not in gc  # left at the model default for Gemini 3.x
    u = p.last_usage
    assert (u.prompt_tokens, u.output_tokens, u.thought_tokens, u.total_tokens) == (100, 20, 7, 127)
    assert KEY not in repr(p)


def test_429_with_retry_info_is_typed_and_never_leaks_the_key():
    def handler(req):
        return httpx.Response(429, json={"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                                                   "message": "Quota exceeded for metric: generate_content_free_tier_requests",
                                                   "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo",
                                                                "retryDelay": "37s"}]}})

    with pytest.raises(ProviderRateLimitedError) as exc:
        _provider(handler).generate_json("s", "p")
    assert exc.value.retry_after_s == 37 and exc.value.daily is False and exc.value.http_status == 429
    assert KEY not in str(exc.value)


def test_429_daily_quota_detected_and_retry_after_header():
    def handler(req):
        return httpx.Response(429, headers={"Retry-After": "120"}, json={"error": {
            "message": "Quota exceeded", "details": [{"@type": "type.googleapis.com/google.rpc.QuotaFailure",
                                                      "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}})

    with pytest.raises(ProviderRateLimitedError) as exc:
        _provider(handler).generate_json("s", "p")
    assert exc.value.daily is True and exc.value.retry_after_s == 120


@pytest.mark.parametrize("status", [500, 503])
def test_server_errors_are_unavailable(status):
    with pytest.raises(ProviderUnavailableError):
        _provider(lambda r: httpx.Response(status, json={"error": {"message": "overloaded"}})).generate_json("s", "p")


def test_timeouts_and_bad_requests():
    def timeout(req):
        raise httpx.ReadTimeout("slow", request=req)

    with pytest.raises(ProviderUnavailableError):
        _provider(timeout).generate_json("s", "p")
    with pytest.raises(ProviderError) as exc:
        _provider(lambda r: httpx.Response(400, json={"error": {"message": "model not found"}})).generate_json("s", "p")
    assert not isinstance(exc.value, ProviderUnavailableError | ProviderRateLimitedError)
    with pytest.raises(ProviderError):
        _provider(lambda r: httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "not json"}]}}]})
                  ).generate_json("s", "p")


def test_deterministic_summary_uses_only_result_values():
    s = summarise_result(["region", "growth"], [["Europe", 0.1234], ["Asia Pacific", 0.05]], 2, False)
    assert "Europe" in s["answer"] and "0.1234" in s["answer"] and "2 rows" in s["answer"]
    assert len(s["key_findings"]) == 2
    one = summarise_result(["total"], [[1234567.891]], 1, False)
    assert one["answer"] == "Result: total = 1,234,567.89."
    assert "no rows" in summarise_result(["x"], [], 0, False)["answer"]


def test_library_fallback_suggests_related_analyses():
    ids = [q["id"] for q in suggest_library_queries("Which region had the highest net sales growth?")]
    assert ids and any("region" in i or "geo" in i or "growth" in i for i in ids)
    assert suggest_library_queries("the of and") == []


def test_base_url_must_be_https_or_loopback():
    from pydantic import ValidationError

    from app.core.config import Settings

    base = {"postgres_password": "x", "readonly_db_password": "y"}
    assert Settings(**base, gemini_base_url="http://127.0.0.1:8099/").gemini_base_url == "http://127.0.0.1:8099"
    assert Settings(**base).gemini_base_url.startswith("https://generativelanguage.googleapis.com")
    for bad in ("http://example.com", "ftp://127.0.0.1", "http://10.0.0.5:8080"):
        with pytest.raises(ValidationError):
            Settings(**base, gemini_base_url=bad)


def test_custom_base_url_is_used():
    seen = {}

    def handler(req):
        seen["url"] = str(req.url)
        return _ok({"a": 1})

    p = GeminiProvider(KEY, "m", client=httpx.Client(transport=httpx.MockTransport(handler)),
                       base_url="http://127.0.0.1:8099")
    p.generate_json("s", "p")
    assert seen["url"] == "http://127.0.0.1:8099/v1beta/models/m:generateContent"
