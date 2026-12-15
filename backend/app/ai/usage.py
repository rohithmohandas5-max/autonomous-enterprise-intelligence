"""AI request budget, cooldowns, usage accounting and response cache.

Everything here is AEIP's own accounting, stored in ``ops.ai_usage``. It is not Google's quota:
there is no official API for the remaining quota of an AI Studio project, so the limits below are
conservative local ceilings, configured through settings:

* ``AI_MAX_REQUESTS_PER_MINUTE`` - provider calls in any rolling 60 seconds.
* ``AI_DAILY_REQUEST_BUDGET``   - provider calls per Pacific-time day (Gemini RPD quotas reset at
  midnight Pacific, so AEIP's day boundary is aligned with it).
* After an HTTP 429 the provider is not called again until the time given by the response
  (``retryDelay`` / ``Retry-After``), 60 s by default, or the next Pacific midnight for a daily quota.

Reliability (v1.1):

* Transient failures (HTTP 5xx, timeouts, and 429s that ask for a short wait) are retried at most
  ``AI_MAX_RETRIES`` times with capped exponential backoff and full jitter, honouring Retry-After.
  Every attempt is a budgeted, recorded provider call. Daily-quota 429s are never retried.
* No retry starts unless it can finish within ``AI_REQUEST_DEADLINE_S`` (the overall request deadline).
* Circuit breaker: after ``AI_BREAKER_FAILURE_THRESHOLD`` consecutive outage failures within
  ``AI_BREAKER_WINDOW_S`` the provider is not called for ``AI_BREAKER_OPEN_S``; then a single trial
  request is allowed (half-open) and success closes the breaker. The state is derived from
  ``ops.ai_usage``, so it is shared by every API instance.
* Single flight: identical questions asked at the same time in one API instance wait for the first
  one and are then answered from the cache, instead of each calling the provider.

Counting and reserving a slot happen in one transaction under a PostgreSQL advisory lock, so
concurrent requests and several API workers cannot overshoot the budget. The state lives in the
database, so it survives restarts.
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.ai.provider import (
    LLMProvider,
    ProviderError,
    ProviderRateLimitedError,
    ProviderUnavailableError,
    TokenUsage,
)
from app.core.config import Settings

log = logging.getLogger(__name__)

PROMPT_VERSION = "2026-12-14.1"  # part of the cache key: change it when prompts change
_LOCK_KEY = 0x4145_4950  # "AEIP"
DEFAULT_RATE_LIMIT_COOLDOWN_S = 60.0
UNAVAILABLE_COOLDOWN_S = 15.0
_sleep = time.sleep  # replaced in tests
_OUTAGE_STATUSES = ("unavailable",)
_DAY_START_SQL = ("(date_trunc('day', now() AT TIME ZONE 'America/Los_Angeles') "
                  "AT TIME ZONE 'America/Los_Angeles')")


class BudgetExceededError(RuntimeError):
    """AEIP's own limit (per minute, per day or a provider cooldown) blocks the request."""

    def __init__(self, code: str, message: str, retry_at: datetime | None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retry_at = retry_at


@dataclass
class Reservation:
    id: int
    started: float


def estimate_tokens(*texts: str) -> int:
    """Rough estimate (~4 characters per token) used only when the provider reports no usage."""
    return max(1, sum(len(t or "") for t in texts) // 4)


def _next_pacific_midnight(conn) -> datetime:
    return conn.execute(text(f"SELECT {_DAY_START_SQL} + interval '1 day'")).scalar()


def _reserve(engine: Engine, settings: Settings, provider: LLMProvider, purpose: str) -> Reservation:
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
        row = conn.execute(text(f"""
            SELECT count(*) FILTER (WHERE provider_call AND created_at > now() - interval '60 seconds') AS minute,
                   count(*) FILTER (WHERE provider_call AND created_at >= {_DAY_START_SQL}) AS today,
                   max(retry_after_at) FILTER (WHERE retry_after_at > now()) AS cooldown,
                   bool_or(status = 'rate_limited') FILTER (WHERE retry_after_at > now()) AS cooldown_from_429,
                   min(created_at) FILTER (WHERE provider_call AND created_at > now() - interval '60 seconds')
                       AS oldest_in_minute
            FROM ops.ai_usage WHERE created_at >= least({_DAY_START_SQL}, now() - interval '1 day')""")).mappings().one()
        blocked: tuple[str, str, datetime | None] | None = _breaker_state(conn, settings)
        if blocked:
            pass
        elif row["cooldown"] is not None and row["cooldown_from_429"]:
            blocked = ("ai_rate_limited", "The Gemini API asked AEIP to slow down. AI questions resume at the time "
                       "shown; dashboards and the SQL workbench keep working.", row["cooldown"])
        elif row["cooldown"] is not None:
            blocked = ("ai_provider_cooling_down", "The Gemini API was unavailable a moment ago, so AEIP is waiting "
                       "briefly before calling it again. Dashboards and the SQL workbench keep working.",
                       row["cooldown"])
        elif settings.ai_daily_request_budget <= 0 or row["today"] >= settings.ai_daily_request_budget:
            blocked = ("ai_daily_budget_exhausted",
                       f"AEIP's daily AI budget of {settings.ai_daily_request_budget} requests is used up. It resets "
                       "at midnight Pacific time.", _next_pacific_midnight(conn))
        elif settings.ai_max_requests_per_minute <= 0 or row["minute"] >= settings.ai_max_requests_per_minute:
            oldest = row["oldest_in_minute"] or datetime.now(UTC)
            blocked = ("ai_minute_limit",
                       f"AEIP allows {settings.ai_max_requests_per_minute} AI requests per minute. Please wait a moment.",
                       oldest + timedelta(seconds=60))
        if blocked:
            code, message, retry_at = blocked
            conn.execute(text("""INSERT INTO ops.ai_usage (provider, model, purpose, provider_call, status, error)
                                 VALUES (:p, :m, :purpose, false, 'blocked', :e)"""),
                         {"p": provider.name, "m": provider.model, "purpose": purpose, "e": code})
        else:
            rid = conn.execute(text("""INSERT INTO ops.ai_usage (provider, model, purpose, provider_call, status)
                                       VALUES (:p, :m, :purpose, true, 'in_flight') RETURNING id"""),
                               {"p": provider.name, "m": provider.model, "purpose": purpose}).scalar_one()
    if blocked:
        raise BudgetExceededError(*blocked)
    return Reservation(rid, time.perf_counter())


def _breaker_state(conn, settings: Settings) -> tuple[str, str, datetime | None] | None:
    """Open (or half-open with a trial in flight) circuit breaker -> a block reason, else None."""
    k = settings.ai_breaker_failure_threshold
    recent = conn.execute(text("""
        SELECT status, created_at FROM ops.ai_usage
        WHERE provider_call AND status <> 'in_flight' AND created_at > now() - make_interval(secs => :w)
        ORDER BY id DESC LIMIT :k"""), {"w": settings.ai_breaker_window_s, "k": k}).all()
    if len(recent) < k or any(r.status not in _OUTAGE_STATUSES for r in recent):
        return None
    last_failure = recent[0].created_at
    open_until = last_failure + timedelta(seconds=settings.ai_breaker_open_s)
    message = ("The Gemini API failed repeatedly, so AEIP paused AI requests (circuit breaker). They resume "
               "automatically; dashboards and the SQL workbench keep working.")
    if datetime.now(UTC) < open_until:
        return ("ai_circuit_open", message, open_until)
    trial = conn.execute(text("""
        SELECT 1 FROM ops.ai_usage WHERE provider_call AND status = 'in_flight' AND created_at > :t
          AND created_at > now() - make_interval(secs => :d) LIMIT 1"""),
        {"t": last_failure, "d": settings.ai_request_deadline_s}).first()
    if trial:  # half-open: one trial request at a time
        return ("ai_circuit_open", message, datetime.now(UTC) + timedelta(seconds=5))
    return None


def _retry_delay(settings: Settings, attempt: int, exc: ProviderError, started: float) -> float | None:
    """Seconds to wait before another attempt, or None when the failure must not be retried."""
    if attempt >= settings.ai_max_retries:
        return None
    retry_after = getattr(exc, "retry_after_s", None)
    if isinstance(exc, ProviderRateLimitedError):
        if exc.daily or (retry_after is not None and retry_after > settings.ai_retry_after_max_s):
            return None
    elif not isinstance(exc, ProviderUnavailableError):
        return None
    cap = min(settings.ai_retry_max_delay_s, settings.ai_retry_base_delay_s * (2 ** attempt))
    delay = random.uniform(0, cap)  # noqa: S311 - full jitter, not a security use
    if retry_after is not None:
        delay = max(delay, retry_after)
    elapsed = time.perf_counter() - started
    if elapsed + delay + settings.gemini_timeout_seconds > settings.ai_request_deadline_s:
        return None
    return delay


def _finish(engine: Engine, res: Reservation, status: str, usage: TokenUsage | None = None,
            http_status: int | None = None, retry_after_at: datetime | None = None, error: str | None = None) -> None:
    u = usage or TokenUsage()
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE ops.ai_usage SET status = :s, http_status = :h, prompt_tokens = :pt, output_tokens = :ot,
                    thought_tokens = :tt, total_tokens = :tot, tokens_estimated = :est, latency_ms = :l,
                    retry_after_at = :ra, error = :e
                WHERE id = :id"""),
                {"s": status, "h": http_status, "pt": u.prompt_tokens, "ot": u.output_tokens, "tt": u.thought_tokens,
                 "tot": u.total_tokens, "est": u.estimated, "l": int((time.perf_counter() - res.started) * 1000),
                 "ra": retry_after_at, "e": (error or None) and error[:500], "id": res.id})
    except Exception:  # accounting must not hide the provider outcome
        log.exception("Could not update ops.ai_usage")


def _log_outcome(status: str, purpose: str, attempts: int, started: float, http_status: int | None) -> None:
    """One structured line per provider call (Cloud Logging metrics read ``jsonPayload.ai``). No prompt text."""
    ms = round((time.perf_counter() - started) * 1000)
    (log.info if status == "success" else log.warning)(
        "AI provider call %s after %d attempt(s), %dms", status, attempts, ms,
        extra={"ai": {"status": status, "purpose": purpose, "attempts": attempts, "latency_ms": ms,
                      "http_status": http_status}})


def call_provider(engine: Engine, settings: Settings, provider: LLMProvider, purpose: str,
                  system: str, prompt: str, schema: dict | None, budget: RequestBudget | None = None) -> dict:
    """One budgeted provider request, with bounded retries of transient failures.

    Raised errors carry ``retry_at`` (when AEIP will call the provider again) and ``attempts``.
    """
    if len(system) + len(prompt) > settings.ai_max_prompt_chars:
        raise ProviderError("The request is too large for the configured prompt limit (AI_MAX_PROMPT_CHARS).")
    started = budget.started if budget else time.perf_counter()
    budget = budget or RequestBudget(started, started + settings.ai_request_deadline_s)
    attempt = 0
    while True:
        budget.remaining()
        res = _reserve(engine, settings, provider, purpose)
        try:
            remaining = budget.remaining()
        except ProviderUnavailableError:
            with engine.begin() as conn:
                conn.execute(text("UPDATE ops.ai_usage SET provider_call=false,status='error' WHERE id=:id"), {"id": res.id})
            raise
        budget.calls += 1
        try:
            from app.ai.provider import GeminiProvider
            if isinstance(provider, GeminiProvider):
                out = provider.generate_json(system, prompt, schema, timeout=min(remaining, settings.gemini_timeout_seconds))
            else:
                out = provider.generate_json(system, prompt, schema)
        except (ProviderRateLimitedError, ProviderUnavailableError) as exc:
            limited = isinstance(exc, ProviderRateLimitedError)
            status = "rate_limited" if limited else "unavailable"
            delay = _retry_delay(settings, attempt, exc, started)
            if delay is not None:
                # Intermediate failure: recorded, but no global cooldown; this request waits and retries.
                _finish(engine, res, status, http_status=exc.http_status, error=f"{exc} (retrying)")
                log.warning("AI provider %s (attempt %d); retrying in %.1fs", status, attempt + 1, delay)
                if budget.cancelled is None:
                    _sleep(delay)
                else:
                    budget.cancelled.wait(min(delay, budget.remaining()))
                attempt += 1
                continue
            if limited:
                with engine.connect() as conn:
                    retry_at = (_next_pacific_midnight(conn) if exc.daily and exc.retry_after_s is None else
                                datetime.now(UTC) + timedelta(seconds=exc.retry_after_s or DEFAULT_RATE_LIMIT_COOLDOWN_S))
            else:
                retry_at = datetime.now(UTC) + timedelta(seconds=exc.retry_after_s or UNAVAILABLE_COOLDOWN_S)
            _finish(engine, res, status, http_status=exc.http_status, retry_after_at=retry_at, error=str(exc))
            exc.retry_at = retry_at  # type: ignore[attr-defined]
            exc.attempts = attempt + 1  # type: ignore[attr-defined]
            _log_outcome(status, purpose, attempt + 1, started, exc.http_status)
            raise
        except ProviderError as exc:
            _finish(engine, res, "error", usage=getattr(provider, "last_usage", None), http_status=exc.http_status,
                    error=str(exc))
            _log_outcome("error", purpose, attempt + 1, started, exc.http_status)
            raise
        except Exception as exc:
            _finish(engine, res, "error", error=type(exc).__name__)
            _log_outcome("error", purpose, attempt + 1, started, None)
            raise
        usage = getattr(provider, "last_usage", None)
        if usage is None or usage.total_tokens is None:
            usage = TokenUsage(estimate_tokens(system, prompt), estimate_tokens(json.dumps(out)), None, None, True)
            usage.total_tokens = (usage.prompt_tokens or 0) + (usage.output_tokens or 0)
        _finish(engine, res, "success", usage=usage, http_status=200)
        _log_outcome("success", purpose, attempt + 1, started, 200)
        budget.remaining()
        return out


# ------------------------------------------------------------------------------ single flight
_flight_guard = threading.Lock()
_flights: dict[str, Future] = {}


@dataclass
class RequestBudget:
    started: float
    deadline: float
    cancelled: threading.Event | None = None
    calls: int = 0

    def remaining(self) -> float:
        if self.cancelled and self.cancelled.is_set():
            raise ProviderUnavailableError("Request cancelled", None)
        left = self.deadline - time.perf_counter()
        if left <= 0:
            raise ProviderUnavailableError("AI deadline exceeded", None)
        return left


def single_flight(key: str, budget: RequestBudget, compute) -> dict:
    """Share the outcome, including failures, even when persistent caching is disabled."""
    with _flight_guard:
        future = _flights.get(key)
        leader = future is None
        if leader:
            future = _flights[key] = Future()
    if not leader:
        while not future.done():
            try:
                future.result(timeout=min(0.1, budget.remaining()))
            except TimeoutError:
                continue
        budget.remaining()
        return {**future.result(), "provider_requests": 0, "deduplicated": True, "cached": True}
    try:
        budget.remaining()
        value = compute()
        budget.remaining()
        future.set_result(value)
        return value
    except BaseException as exc:
        future.set_exception(exc)
        raise
    finally:
        with _flight_guard:
            del _flights[key]


def record_cache_hit(engine: Engine, provider_name: str, model: str | None) -> None:
    try:
        with engine.begin() as conn:
            conn.execute(text("""INSERT INTO ops.ai_usage (provider, model, purpose, provider_call, status)
                                 VALUES (:p, :m, 'cache_hit', false, 'cached')"""), {"p": provider_name, "m": model})
    except Exception:
        log.exception("Could not record cache hit")


# ------------------------------------------------------------------------------ cache
def normalise_question(q: str) -> str:
    """Case, whitespace, '?'/'!' and trailing full stops do not change the question."""
    q = (q or "").lower().replace("?", " ").replace("!", " ")
    return " ".join(q.split()).rstrip(" .")


def data_version(engine: Engine) -> str:
    """Identifies the warehouse build: the latest successful pipeline run."""
    with engine.connect() as conn:
        row = conn.execute(text("""SELECT run_id, finished_at FROM ops.pipeline_runs WHERE status = 'success'
                                   ORDER BY finished_at DESC NULLS LAST LIMIT 1""")).first()
    return f"{row.run_id}" if row else "unversioned"


def cache_key(question: str, model: str, version: str, context: dict | None) -> str:
    payload = json.dumps({"q": normalise_question(question), "m": model, "v": version, "p": PROMPT_VERSION,
                          "c": context or {}}, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def cache_get(engine: Engine, key: str) -> dict | None:
    with engine.begin() as conn:
        row = conn.execute(text("""UPDATE ops.ai_response_cache SET hits = hits + 1
                                   WHERE cache_key = :k AND expires_at > now() RETURNING response"""),
                           {"k": key}).first()
    return row[0] if row else None


def cache_put(engine: Engine, settings: Settings, key: str, question: str, version: str, model: str | None,
              response: dict, ttl_hours: float | None = None) -> None:
    ttl = settings.ai_cache_ttl_hours if ttl_hours is None else ttl_hours
    try:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM ops.ai_response_cache WHERE expires_at <= now()"))
            conn.execute(text("""
                INSERT INTO ops.ai_response_cache (cache_key, question, data_version, model, response, expires_at)
                VALUES (:k, :q, :v, :m, CAST(:r AS jsonb), now() + make_interval(secs => :ttl))
                ON CONFLICT (cache_key) DO UPDATE SET response = EXCLUDED.response, expires_at = EXCLUDED.expires_at,
                    created_at = now()"""),
                {"k": key, "q": question[:1000], "v": version, "m": model, "r": json.dumps(response, default=str),
                 "ttl": float(ttl) * 3600})
    except Exception:
        log.exception("Could not write the AI response cache")


def cache_load_any(engine: Engine, key: str) -> dict | None:
    """Stored response even if expired (used by the explicit 'explain' action on a shown answer)."""
    with engine.connect() as conn:
        row = conn.execute(text("SELECT response FROM ops.ai_response_cache WHERE cache_key = :k"), {"k": key}).first()
    return row[0] if row else None


def invalidate_cache(engine: Engine) -> int:
    """Called after every warehouse refresh. Keys also embed the data version, so this is belt and braces."""
    with engine.begin() as conn:
        if not conn.execute(text("SELECT to_regclass('ops.ai_response_cache') IS NOT NULL")).scalar():
            return 0
        return conn.execute(text("DELETE FROM ops.ai_response_cache")).rowcount or 0


# ------------------------------------------------------------------------------ reporting
def usage_summary(engine: Engine, settings: Settings) -> dict[str, Any]:
    with engine.connect() as conn:
        r = conn.execute(text(f"""
            SELECT count(*) FILTER (WHERE provider_call) AS total_requests,
                   count(*) FILTER (WHERE provider_call AND created_at >= {_DAY_START_SQL}) AS requests_today,
                   count(*) FILTER (WHERE provider_call AND created_at >= date_trunc('month', now())) AS requests_month,
                   count(*) FILTER (WHERE provider_call AND created_at > now() - interval '60 seconds') AS requests_last_minute,
                   count(*) FILTER (WHERE status = 'cached') AS cached_responses,
                   count(*) FILTER (WHERE status = 'rate_limited') AS rate_limit_errors,
                   count(*) FILTER (WHERE status IN ('error', 'unavailable')) AS failed_requests,
                   count(*) FILTER (WHERE status = 'blocked') AS blocked_by_aeip_limits,
                   coalesce(sum(prompt_tokens), 0) AS input_tokens,
                   coalesce(sum(output_tokens), 0) AS output_tokens,
                   coalesce(sum(thought_tokens), 0) AS thought_tokens,
                   bool_or(tokens_estimated) AS any_estimated,
                   max(retry_after_at) FILTER (WHERE retry_after_at > now()) AS cooldown_until,
                   {_DAY_START_SQL} + interval '1 day' AS budget_resets_at
            FROM ops.ai_usage""")).mappings().one()
        recent = [dict(x) for x in conn.execute(text("""
            SELECT created_at, model, purpose, status, http_status, prompt_tokens, output_tokens, total_tokens,
                   latency_ms FROM ops.ai_usage ORDER BY id DESC LIMIT 20""")).mappings()]
        cache = conn.execute(text("""SELECT count(*) FILTER (WHERE expires_at > now()) AS live, count(*) AS total
                                     FROM ops.ai_response_cache""")).mappings().one()
    today = int(r["requests_today"])
    return {
        "accounting": "AEIP's own request accounting. It is not the remaining quota of the Google AI Studio project, "
                      "which only AI Studio shows.",
        "provider": "gemini", "model": settings.gemini_model, "configured": settings.gemini_configured,
        "limits": {"daily_request_budget": settings.ai_daily_request_budget,
                   "max_requests_per_minute": settings.ai_max_requests_per_minute,
                   "cache_ttl_hours": settings.ai_cache_ttl_hours, "max_repair_attempts": settings.ai_max_repair_attempts,
                   "day_boundary": "midnight America/Los_Angeles"},
        "total_requests": int(r["total_requests"]), "requests_today": today, "requests_this_month": int(r["requests_month"]),
        "requests_last_minute": int(r["requests_last_minute"]),
        "daily_budget_remaining": max(0, settings.ai_daily_request_budget - today),
        "budget_resets_at": r["budget_resets_at"], "cooldown_until": r["cooldown_until"],
        "input_tokens": int(r["input_tokens"]), "output_tokens": int(r["output_tokens"]),
        "thought_tokens": int(r["thought_tokens"]), "tokens_include_estimates": bool(r["any_estimated"]),
        "cached_responses": int(r["cached_responses"]), "rate_limit_errors": int(r["rate_limit_errors"]),
        "failed_requests": int(r["failed_requests"]), "blocked_by_aeip_limits": int(r["blocked_by_aeip_limits"]),
        "cache_entries": {"live": int(cache["live"]), "total": int(cache["total"])},
        "recent": recent,
    }

