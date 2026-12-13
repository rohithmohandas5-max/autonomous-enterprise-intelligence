"""AI request budget, provider cooldowns, response cache and the related API behaviour (no live model calls)."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.ai import analyst, usage
from app.ai.provider import ProviderRateLimitedError, ProviderUnavailableError, TokenUsage

pytestmark = pytest.mark.integration

PLAN = {"answerable": True, "reason": "", "approach": "count",
        "sql": "SELECT COUNT(*) AS countries FROM analytics.dim_geography"}


class CountingProvider:
    name = "fake"
    model = "fake-model"

    def __init__(self, error: Exception | None = None, usage_: TokenUsage | None = None):
        self.calls = 0
        self.error = error
        self.last_usage = usage_

    def generate_json(self, system, prompt, response_schema=None):
        self.calls += 1
        if self.error:
            raise self.error
        return dict(PLAN)


@pytest.fixture(scope="module")
def engines():
    from app.core.config import get_settings
    from app.database.session import get_engine, get_readonly_engine

    return get_engine(), get_readonly_engine(), get_settings()


@pytest.fixture(autouse=True)
def isolation(engines):
    eng = engines[0]
    with eng.connect() as conn:
        start_id = conn.execute(text("SELECT coalesce(max(id), 0) FROM ops.ai_usage")).scalar()
        started = conn.execute(text("SELECT now()")).scalar()
    yield
    with eng.begin() as conn:
        conn.execute(text("DELETE FROM ops.ai_usage WHERE id > :i"), {"i": start_id})
        conn.execute(text("DELETE FROM ops.ai_response_cache WHERE created_at >= :t"), {"t": started})


def _calls(eng, since_id: int) -> int:
    with eng.connect() as conn:
        return conn.execute(text("SELECT count(*) FROM ops.ai_usage WHERE provider_call AND id > :i"), {"i": since_id}).scalar()


def _max_id(eng) -> int:
    with eng.connect() as conn:
        return conn.execute(text("SELECT coalesce(max(id), 0) FROM ops.ai_usage")).scalar()


def _settings(settings, **kw):
    with_defaults = {"ai_cache_ttl_hours": 0, "ai_daily_request_budget": 10_000, "ai_max_requests_per_minute": 10_000}
    return settings.model_copy(update={**with_defaults, **kw})


def _current_counts(eng):
    with eng.connect() as conn:
        return conn.execute(text("""
            SELECT count(*) FILTER (WHERE provider_call AND created_at > now() - interval '60 seconds'),
                   count(*) FILTER (WHERE provider_call AND created_at >= (date_trunc('day', now() AT TIME ZONE
                       'America/Los_Angeles') AT TIME ZONE 'America/Los_Angeles'))
            FROM ops.ai_usage""")).one()


def test_per_minute_limit_blocks_without_calling_the_provider(engines):
    eng, ro, settings = engines
    minute, _ = _current_counts(eng)
    st = _settings(settings, ai_max_requests_per_minute=minute + 2)
    p = CountingProvider()
    analyst.ask(eng, ro, st, p, "q1 minute")
    analyst.ask(eng, ro, st, p, "q2 minute")
    with pytest.raises(usage.BudgetExceededError) as exc:
        analyst.ask(eng, ro, st, p, "q3 minute")
    assert exc.value.code == "ai_minute_limit" and exc.value.retry_at is not None
    assert p.calls == 2


def test_daily_budget_blocks_and_reports_reset_time(engines):
    eng, ro, settings = engines
    _, today = _current_counts(eng)
    st = _settings(settings, ai_daily_request_budget=today + 1)
    p = CountingProvider()
    analyst.ask(eng, ro, st, p, "q1 daily")
    with pytest.raises(usage.BudgetExceededError) as exc:
        analyst.ask(eng, ro, st, p, "q2 daily")
    assert exc.value.code == "ai_daily_budget_exhausted"
    assert exc.value.retry_at > datetime.now(UTC)
    assert p.calls == 1
    zero = _settings(settings, ai_daily_request_budget=0)
    with pytest.raises(usage.BudgetExceededError):
        analyst.ask(eng, ro, zero, p, "q3 daily")
    assert p.calls == 1


def test_http_429_sets_a_cooldown_and_no_retry_loop(engines):
    eng, ro, settings = engines
    st = _settings(settings)
    limited = CountingProvider(ProviderRateLimitedError("quota", retry_after_s=30, daily=False))
    with pytest.raises(ProviderRateLimitedError) as exc:
        analyst.ask(eng, ro, st, limited, "q rate limited")
    assert limited.calls == 1  # not retried
    assert 25 <= (exc.value.retry_at - datetime.now(UTC)).total_seconds() <= 31
    healthy = CountingProvider()
    with pytest.raises(usage.BudgetExceededError) as blocked:
        analyst.ask(eng, ro, st, healthy, "q during cooldown")
    assert blocked.value.code == "ai_rate_limited" and healthy.calls == 0
    summary = usage.usage_summary(eng, st)
    assert summary["cooldown_until"] is not None and summary["rate_limit_errors"] >= 1


def test_daily_quota_429_waits_until_pacific_midnight(engines):
    eng, ro, settings = engines
    p = CountingProvider(ProviderRateLimitedError("per day", retry_after_s=None, daily=True))
    with pytest.raises(ProviderRateLimitedError) as exc:
        analyst.ask(eng, ro, _settings(settings), p, "q daily quota")
    summary = usage.usage_summary(eng, settings)
    assert exc.value.retry_at == summary["budget_resets_at"]


def test_provider_unavailable_is_recorded_with_short_cooldown(engines):
    eng, ro, settings = engines
    p = CountingProvider(ProviderUnavailableError("down", 503))
    with pytest.raises(ProviderUnavailableError) as exc:
        analyst.ask(eng, ro, _settings(settings), p, "q unavailable")
    assert (exc.value.retry_at - datetime.now(UTC)).total_seconds() <= usage.UNAVAILABLE_COOLDOWN_S + 1
    with eng.connect() as conn:
        assert conn.execute(text("SELECT status FROM ops.ai_usage ORDER BY id DESC LIMIT 1")).scalar() == "unavailable"


def test_cache_serves_repeats_and_respects_context_and_data_version(engines):
    eng, ro, settings = engines
    st = _settings(settings, ai_cache_ttl_hours=1)
    p = CountingProvider(usage_=TokenUsage(120, 30, 5, 155))
    since = _max_id(eng)
    first = analyst.ask(eng, ro, st, p, "How many countries are there? (cache test)")
    second = analyst.ask(eng, ro, st, p, "  how many   COUNTRIES are there (cache test)  ")
    assert first["cached"] is False and second["cached"] is True and p.calls == 1
    assert second["answer"] == first["answer"]
    other = analyst.ask(eng, ro, st, p, "How many countries are there? (cache test)",
                        context={"regions": ["Europe"]})
    assert other["cached"] is False and p.calls == 2  # different filters -> different key
    assert _calls(eng, since) == 2
    with eng.connect() as conn:
        row = conn.execute(text("""SELECT prompt_tokens, output_tokens, total_tokens, tokens_estimated FROM ops.ai_usage
                                   WHERE provider_call AND id > :i ORDER BY id LIMIT 1"""), {"i": since}).one()
    assert tuple(row) == (120, 30, 155, False)
    assert usage.cache_key("q", "m", "v1", None) != usage.cache_key("q", "m", "v2", None)
    assert usage.invalidate_cache(eng) >= 1
    analyst.ask(eng, ro, st, p, "How many countries are there? (cache test)")
    assert p.calls == 3


def test_usage_tokens_are_estimated_when_provider_reports_none(engines):
    eng, ro, settings = engines
    since = _max_id(eng)
    analyst.ask(eng, ro, _settings(settings), CountingProvider(), "q estimate")
    with eng.connect() as conn:
        est, total = conn.execute(text("""SELECT tokens_estimated, total_tokens FROM ops.ai_usage
                                          WHERE provider_call AND id > :i"""), {"i": since}).one()
    assert est is True and total > 0


def test_api_returns_429_with_retry_after_and_fallback(engines):
    from app.api import routes_intel
    from app.main import app

    eng, _, settings = engines
    _, today = _current_counts(eng)
    st = settings.model_copy(update={"ai_daily_request_budget": today, "gemini_api_key": settings.gemini_api_key
                                     or __import__("pydantic").SecretStr("test-key-not-used")})
    app.dependency_overrides[routes_intel.settings_dep] = lambda: st
    try:
        client = TestClient(app)
        r = client.post("/api/v1/ai/ask", json={"question": "Which region had the highest net sales growth?",
                                                "use_cache": False})
        assert r.status_code == 429, r.text
        body = r.json()["detail"]
        assert body["code"] == "ai_daily_budget_exhausted" and body["retry_at"]
        assert int(r.headers["retry-after"]) >= 1
        assert body["fallback"]["suggested_queries"]
        assert "test-key-not-used" not in r.text
    finally:
        app.dependency_overrides.clear()


def test_usage_and_explain_endpoints(engines):
    from app.main import app

    client = TestClient(app)
    u = client.get("/api/v1/ai/usage")
    assert u.status_code == 200
    body = u.json()
    assert "not the remaining quota" in body["accounting"]
    assert body["limits"]["daily_request_budget"] >= 0 and "daily_budget_remaining" in body
    assert client.post("/api/v1/ai/explain", json={"response_id": "nothex"}).status_code == 422
