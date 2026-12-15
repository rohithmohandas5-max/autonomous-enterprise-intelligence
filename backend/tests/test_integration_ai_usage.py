"""AI request budget, provider cooldowns, response cache and the related API behaviour (no live model calls)."""

from datetime import UTC, datetime

import pytest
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


def test_http_429_sets_a_cooldown_and_no_retry_loop(engines, no_sleep):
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


def test_provider_unavailable_is_recorded_with_short_cooldown(engines, no_sleep):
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


def test_api_returns_429_with_retry_after_and_fallback(engines, client):
    from app.api import routes_intel
    from app.main import app

    eng, _, settings = engines
    _, today = _current_counts(eng)
    st = settings.model_copy(update={"ai_daily_request_budget": today, "gemini_api_key": settings.gemini_api_key
                                     or __import__("pydantic").SecretStr("test-key-not-used")})
    app.dependency_overrides[routes_intel.settings_dep] = lambda: st
    try:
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


def test_usage_and_explain_endpoints(engines, client):
    u = client.get("/api/v1/ai/usage")
    assert u.status_code == 200
    body = u.json()
    assert "not the remaining quota" in body["accounting"]
    assert body["limits"]["daily_request_budget"] >= 0 and "daily_budget_remaining" in body
    assert client.post("/api/v1/ai/explain", json={"response_id": "nothex"}).status_code == 422


# ------------------------------------------------------------------ v1.1 reliability (mocked provider only)
class ScriptedProvider:
    """Raises/returns the scripted outcomes in order (an Exception instance is raised)."""

    name = "fake"
    model = "fake-model"

    def __init__(self, *outcomes, pause_s: float = 0.0):
        self.outcomes = list(outcomes)
        self.calls = 0
        self.pause_s = pause_s
        self.last_usage = None

    def generate_json(self, system, prompt, response_schema=None):
        import time as _t

        self.calls += 1
        if self.pause_s:
            _t.sleep(self.pause_s)
        nxt = self.outcomes.pop(0) if self.outcomes else dict(PLAN)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


@pytest.fixture
def no_sleep(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(usage, "_sleep", slept.append)
    return slept


def _statuses(eng, since_id):
    with eng.connect() as conn:
        return [s for (s,) in conn.execute(text("SELECT status FROM ops.ai_usage WHERE provider_call AND id > :i "
                                                "ORDER BY id"), {"i": since_id})]


def test_transient_503_is_retried_with_backoff_then_succeeds(engines, no_sleep):
    eng, ro, settings = engines
    since = _max_id(eng)
    p = ScriptedProvider(ProviderUnavailableError("down", 503), ProviderUnavailableError("down", 503))
    out = analyst.ask(eng, ro, _settings(settings, ai_max_retries=2), p, "q retry then success")
    assert out["status"] == "success" and p.calls == 3
    assert _statuses(eng, since) == ["unavailable", "unavailable", "success"]  # every attempt is accounted
    assert len(no_sleep) == 2 and no_sleep[0] <= settings.ai_retry_base_delay_s and no_sleep[1] <= 2 * settings.ai_retry_base_delay_s
    assert usage.usage_summary(eng, settings)["cooldown_until"] is None  # intermediate failures set no cooldown


def test_retries_are_bounded_and_the_final_failure_sets_a_cooldown(engines, no_sleep):
    eng, ro, settings = engines
    p = ScriptedProvider(*[ProviderUnavailableError("down", 503)] * 10)
    with pytest.raises(ProviderUnavailableError) as exc:
        analyst.ask(eng, ro, _settings(settings, ai_max_retries=2, ai_breaker_failure_threshold=50), p, "q bounded")
    assert p.calls == 3 and exc.value.attempts == 3 and exc.value.retry_at is not None


def test_short_retry_after_429_is_honoured_long_one_is_not(engines, no_sleep):
    eng, ro, settings = engines
    p = ScriptedProvider(ProviderRateLimitedError("slow down", retry_after_s=3, daily=False))
    assert analyst.ask(eng, ro, _settings(settings), p, "q short 429")["status"] == "success"
    assert p.calls == 2 and no_sleep[0] >= 3  # waited at least Retry-After
    long_ = ScriptedProvider(ProviderRateLimitedError("slow down", retry_after_s=45, daily=False))
    with pytest.raises(ProviderRateLimitedError):
        analyst.ask(eng, ro, _settings(settings), long_, "q long 429")
    assert long_.calls == 1


def test_client_errors_are_never_retried(engines, no_sleep):
    from app.ai.provider import ProviderError

    eng, ro, settings = engines
    p = ScriptedProvider(ProviderError("bad request", 400))
    with pytest.raises(ProviderError):
        analyst.ask(eng, ro, _settings(settings), p, "q 400")
    assert p.calls == 1 and no_sleep == []


def test_retry_delay_jitter_and_deadline(engines):
    import time as _t

    _, _, settings = engines
    st = _settings(settings, ai_max_retries=3, ai_retry_base_delay_s=1, ai_retry_max_delay_s=4,
                   ai_request_deadline_s=90, gemini_timeout_seconds=30)
    err = ProviderUnavailableError("down", 503)
    now = _t.perf_counter()
    delays = [usage._retry_delay(st, a, err, now) for a in (0, 1, 2) for _ in range(50)]
    assert all(d is not None and 0 <= d <= 4 for d in delays) and len({round(d, 3) for d in delays}) > 10
    assert usage._retry_delay(st, 3, err, now) is None  # attempts exhausted
    assert usage._retry_delay(st, 0, err, now - 70) is None  # would overrun the 90 s deadline
    daily = ProviderRateLimitedError("per day", retry_after_s=None, daily=True)
    assert usage._retry_delay(st, 0, daily, now) is None


def test_circuit_breaker_opens_then_half_opens(engines, no_sleep):
    eng, ro, settings = engines
    st = _settings(settings, ai_max_retries=2, ai_breaker_failure_threshold=3, ai_breaker_open_s=60)
    since = _max_id(eng)
    with pytest.raises(ProviderUnavailableError):
        analyst.ask(eng, ro, st, ScriptedProvider(*[ProviderUnavailableError("down", 503)] * 3), "q trip breaker")
    healthy = ScriptedProvider()
    with pytest.raises(usage.BudgetExceededError) as exc:
        analyst.ask(eng, ro, st, healthy, "q while open")
    assert exc.value.code == "ai_circuit_open" and healthy.calls == 0
    # Time passes beyond the open period (and the 503 cooldown).
    with eng.begin() as conn:
        conn.execute(text("""UPDATE ops.ai_usage SET created_at = created_at - interval '70 seconds',
                             retry_after_at = NULL WHERE id > :i"""), {"i": since})
        # A trial request already in flight keeps the breaker closed to others (half-open).
        trial = conn.execute(text("""INSERT INTO ops.ai_usage (provider, model, purpose, provider_call, status)
                                     VALUES ('fake', 'fake-model', 'plan', true, 'in_flight') RETURNING id""")).scalar()
    with pytest.raises(usage.BudgetExceededError):
        analyst.ask(eng, ro, st, healthy, "q half open busy")
    with eng.begin() as conn:
        conn.execute(text("DELETE FROM ops.ai_usage WHERE id = :i"), {"i": trial})
    assert analyst.ask(eng, ro, st, healthy, "q half open trial")["status"] == "success"
    assert analyst.ask(eng, ro, st, healthy, "q closed again")["status"] == "success" and healthy.calls == 2


def test_identical_concurrent_questions_call_the_provider_once(engines):
    from concurrent.futures import ThreadPoolExecutor

    eng, ro, settings = engines
    st = _settings(settings, ai_cache_ttl_hours=1)
    p = ScriptedProvider(pause_s=0.6)
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda _: analyst.ask(eng, ro, st, p, "How many countries? (single flight)"), range(3)))
    assert p.calls == 1
    assert sum(1 for r in results if r.get("deduplicated")) == 2
    assert len({r["answer"] for r in results}) == 1


def test_api_maps_open_breaker_to_503_with_retry_after(engines, client, monkeypatch):
    from app.api import routes_intel
    from app.main import app

    eng, _, settings = engines
    st = _settings(settings, gemini_api_key=settings.gemini_api_key or __import__("pydantic").SecretStr("unused-key"),
                   ai_breaker_failure_threshold=2)
    with eng.begin() as conn:
        for _ in range(2):
            conn.execute(text("""INSERT INTO ops.ai_usage (provider, model, purpose, provider_call, status, http_status)
                                 VALUES ('gemini', 'm', 'plan', true, 'unavailable', 503)"""))
    app.dependency_overrides[routes_intel.settings_dep] = lambda: st
    try:
        r = client.post("/api/v1/ai/ask", json={"question": "Revenue by region?", "use_cache": False})
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 503 and r.json()["detail"]["code"] == "ai_circuit_open"
    assert int(r.headers["retry-after"]) >= 1 and r.json()["detail"]["fallback"]["suggested_queries"]


def test_outage_cooldown_is_reported_as_unavailability_not_rate_limit(engines, no_sleep):
    eng, ro, settings = engines
    st = _settings(settings, ai_max_retries=0, ai_breaker_failure_threshold=50)
    with pytest.raises(ProviderUnavailableError):
        analyst.ask(eng, ro, st, ScriptedProvider(ProviderUnavailableError("down", 503)), "q outage")
    with pytest.raises(usage.BudgetExceededError) as exc:
        analyst.ask(eng, ro, st, ScriptedProvider(), "q during outage cooldown")
    assert exc.value.code == "ai_provider_cooling_down"


def test_each_provider_call_logs_one_structured_outcome(engines, no_sleep, caplog):
    eng, ro, settings = engines
    st = _settings(settings, ai_max_retries=1, ai_breaker_failure_threshold=50)
    caplog.set_level("INFO", logger=usage.log.name)
    with pytest.raises(ProviderUnavailableError):
        analyst.ask(eng, ro, st, ScriptedProvider(ProviderUnavailableError("down", 503),
                                                  ProviderUnavailableError("down", 503)), "q structured log")
    outcomes = [r.ai for r in caplog.records if hasattr(r, "ai")]
    assert outcomes == [{**outcomes[0], "status": "unavailable", "attempts": 2, "http_status": 503}]
    assert "q structured log" not in caplog.text  # the question is never logged


def test_rejected_request_persists_without_provider_call(engines):
    eng, ro, settings = engines
    provider = CountingProvider()
    before = _max_id(eng)
    with pytest.raises(usage.BudgetExceededError):
        analyst.ask(eng, ro, _settings(settings, ai_daily_request_budget=0), provider, "blocked")
    with eng.connect() as conn:
        assert conn.execute(text("SELECT status,provider_call FROM ops.ai_usage WHERE id>:i"),
                            {"i": before}).one() == ("blocked", False)
    assert provider.calls == 0


def test_cancelled_question_never_reserves(engines):
    import threading
    eng, ro, settings = engines
    event = threading.Event()
    event.set()
    before = _max_id(eng)
    with pytest.raises(ProviderUnavailableError, match="cancelled"):
        analyst.ask(eng, ro, settings, CountingProvider(), "cancel", cancelled=event)
    assert _max_id(eng) == before


def test_actual_attempt_count(engines, no_sleep):
    eng, ro, settings = engines
    provider = ScriptedProvider(ProviderUnavailableError("busy", 503), PLAN)
    answer = analyst.ask(eng, ro, _settings(settings, ai_breaker_failure_threshold=50), provider, "count retries")
    assert answer["provider_requests"] == 2


def test_retry_cannot_restart_deadline(engines, monkeypatch):
    eng, _, settings = engines
    now = [100.0]
    fake_time = type("Clock", (), {"perf_counter": staticmethod(lambda: now[0])})
    monkeypatch.setattr(usage, "time", fake_time)
    monkeypatch.setattr(usage, "_sleep", lambda _: now.__setitem__(0, 201.0))
    provider = ScriptedProvider(ProviderUnavailableError("busy", 503), PLAN)
    budget = usage.RequestBudget(100.0, 190.0)
    with pytest.raises(ProviderUnavailableError, match="deadline"):
        usage.call_provider(eng, _settings(settings, gemini_timeout_seconds=10), provider,
                            "plan", "system", "prompt", None, budget)
    assert provider.calls == budget.calls == 1
