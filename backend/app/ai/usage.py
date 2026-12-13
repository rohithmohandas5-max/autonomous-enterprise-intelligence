"""AI request budget, cooldowns, usage accounting and response cache.

Everything here is AEIP's own accounting, stored in ``ops.ai_usage``. It is not Google's quota:
there is no official API for the remaining quota of an AI Studio project, so the limits below are
conservative local ceilings, configured through settings:

* ``AI_MAX_REQUESTS_PER_MINUTE`` - provider calls in any rolling 60 seconds.
* ``AI_DAILY_REQUEST_BUDGET``   - provider calls per Pacific-time day (Gemini RPD quotas reset at
  midnight Pacific, so AEIP's day boundary is aligned with it).
* After an HTTP 429 the provider is not called again until the time given by the response
  (``retryDelay`` / ``Retry-After``), 60 s by default, or the next Pacific midnight for a daily quota.

Counting and reserving a slot happen in one transaction under a PostgreSQL advisory lock, so
concurrent requests and several API workers cannot overshoot the budget. The state lives in the
database, so it survives restarts.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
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
                   min(created_at) FILTER (WHERE provider_call AND created_at > now() - interval '60 seconds')
                       AS oldest_in_minute
            FROM ops.ai_usage WHERE created_at >= least({_DAY_START_SQL}, now() - interval '1 day')""")).mappings().one()
        blocked: tuple[str, str, datetime | None] | None = None
        if row["cooldown"] is not None:
            blocked = ("ai_rate_limited", "The Gemini API asked AEIP to slow down. AI questions resume at the time "
                       "shown; dashboards and the SQL workbench keep working.", row["cooldown"])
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
            raise BudgetExceededError(code, message, retry_at)
        rid = conn.execute(text("""INSERT INTO ops.ai_usage (provider, model, purpose, provider_call, status)
                                   VALUES (:p, :m, :purpose, true, 'in_flight') RETURNING id"""),
                           {"p": provider.name, "m": provider.model, "purpose": purpose}).scalar_one()
    return Reservation(rid, time.perf_counter())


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


def call_provider(engine: Engine, settings: Settings, provider: LLMProvider, purpose: str,
                  system: str, prompt: str, schema: dict | None) -> dict:
    """One budgeted provider call. Never retries; 429/503 set a cooldown instead."""
    if len(system) + len(prompt) > settings.ai_max_prompt_chars:
        raise ProviderError("The request is too large for the configured prompt limit (AI_MAX_PROMPT_CHARS).")
    res = _reserve(engine, settings, provider, purpose)
    try:
        out = provider.generate_json(system, prompt, schema)
    except ProviderRateLimitedError as exc:
        with engine.connect() as conn:
            retry_at = (_next_pacific_midnight(conn) if exc.daily and exc.retry_after_s is None else
                        datetime.now(UTC) + timedelta(seconds=exc.retry_after_s or DEFAULT_RATE_LIMIT_COOLDOWN_S))
        _finish(engine, res, "rate_limited", http_status=429, retry_after_at=retry_at, error=str(exc))
        exc.retry_at = retry_at  # type: ignore[attr-defined]
        raise
    except ProviderUnavailableError as exc:
        retry_at = datetime.now(UTC) + timedelta(seconds=exc.retry_after_s or UNAVAILABLE_COOLDOWN_S)
        _finish(engine, res, "unavailable", http_status=exc.http_status, retry_after_at=retry_at, error=str(exc))
        exc.retry_at = retry_at  # type: ignore[attr-defined]
        raise
    except ProviderError as exc:
        _finish(engine, res, "error", usage=getattr(provider, "last_usage", None), http_status=exc.http_status,
                error=str(exc))
        raise
    except Exception as exc:
        _finish(engine, res, "error", error=type(exc).__name__)
        raise
    usage = getattr(provider, "last_usage", None)
    if usage is None or usage.total_tokens is None:
        usage = TokenUsage(estimate_tokens(system, prompt), estimate_tokens(json.dumps(out)), None, None, True)
        usage.total_tokens = (usage.prompt_tokens or 0) + (usage.output_tokens or 0)
    _finish(engine, res, "success", usage=usage, http_status=200)
    return out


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

