"""AI analyst: question -> SQL plan (one LLM request) -> guard -> read-only execution -> summary computed in Python.

Security does not depend on the prompt. The LLM only proposes SQL text; ``sql_guard`` validates
it, and ``executor`` runs it as a read-only role with a timeout and row cap. The answer shown by
default is computed from the result in Python, so a normal question costs one provider request.
An AI-written interpretation is a separate, user-triggered request (``explain``); it only sees the
query result and its numbers are checked against it. Provider calls go through ``app.ai.usage``
(budget, cooldown, usage accounting, cache).
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.ai import usage
from app.ai.catalog import load_catalog
from app.ai.executor import QueryExecutionError, execute_validated
from app.ai.provider import LLMProvider, ProviderError
from app.ai.sql_guard import SqlValidationError, validate_sql
from app.core.config import Settings

log = logging.getLogger(__name__)

MAX_QUESTION_LENGTH = 1000
MAX_ROWS_TO_LLM = 60

SQL_SYSTEM = """You are a careful analytics engineer for an e-commerce company's PostgreSQL warehouse.
Write ONE read-only PostgreSQL SELECT query that answers the user's question using ONLY the tables listed.
Rules:
- Use schema-qualified table names (analytics.x or ml.x). Never use other schemas or system catalogs.
- SELECT (with optional CTEs) only. No data modification, no DDL, no functions that access files or settings.
- Aggregate in SQL; return at most 50 rows; give columns clear snake_case aliases; round money to 2 decimals.
- Revenue means SUM(net_sales) from analytics.fact_sales WHERE is_revenue_order unless stated otherwise.
- The data is SYNTHETIC (simulated) and runs from the earliest to the latest order date (see the date range given below); for "last month"/"recent"
  questions, compute relative to (SELECT MAX(order_date) FROM analytics.fact_orders), not CURRENT_DATE.
- ml.* tables hold model outputs (predictions), not observations; filter model_run_id to the selected run.
- If the question cannot be answered from these tables, set answerable=false and explain why.
Return JSON: {"answerable": bool, "reason": str, "sql": str, "approach": str}."""

ANSWER_SYSTEM = """You are a business analyst. Answer the user's question using ONLY the query result provided.
Rules:
- Every number you state must come from the result (you may round it). Do not invent figures, causes or benchmarks.
- If the result is empty or does not answer the question, say so plainly.
- Separate observations (in the data) from hypotheses (possible explanations to investigate) and label hypotheses.
- The data is synthetic demonstration data; do not present it as real company performance.
Return JSON: {"answer": str, "key_findings": [{"statement": str, "evidence": str}], "hypotheses": [str],
"caveats": [str], "suggested_followups": [str]}."""

SQL_SCHEMA = {
    "type": "OBJECT",
    "properties": {"answerable": {"type": "BOOLEAN"}, "reason": {"type": "STRING"}, "sql": {"type": "STRING"},
                   "approach": {"type": "STRING"}},
    "required": ["answerable", "reason", "sql", "approach"],
}
ANSWER_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "answer": {"type": "STRING"},
        "key_findings": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "statement": {"type": "STRING"}, "evidence": {"type": "STRING"}}, "required": ["statement", "evidence"]}},
        "hypotheses": {"type": "ARRAY", "items": {"type": "STRING"}},
        "caveats": {"type": "ARRAY", "items": {"type": "STRING"}},
        "suggested_followups": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["answer", "key_findings", "hypotheses", "caveats", "suggested_followups"],
}


class SqlPlan(BaseModel):
    answerable: bool
    reason: str = ""
    sql: str = ""
    approach: str = ""


class Finding(BaseModel):
    statement: str
    evidence: str = ""


class Interpretation(BaseModel):
    answer: str
    key_findings: list[Finding] = Field(default_factory=list)
    hypotheses: list[str] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)
    suggested_followups: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------------------ grounding
_NUM = re.compile(r"(?<![\w.])[-+]?\$?\d[\d,]*(?:\.\d+)?\s*(?:%|[kKmMbB](?![a-zA-Z]))?")


def _parse_number(token: str) -> tuple[float, bool, float]:
    """Returns (value, is_percent, multiplier)."""
    t = token.strip().replace("$", "").replace(",", "")
    is_pct = t.endswith("%")
    mult = 1.0
    if t and t[-1] in "kKmMbB":
        mult = {"k": 1e3, "m": 1e6, "b": 1e9}[t[-1].lower()]
        t = t[:-1]
    t = t.rstrip("%").strip()
    return float(t), is_pct, mult


def grounding_check(answer_texts: list[str], result: dict) -> dict:
    """Checks that numbers in the answer appear (allowing rounding, %, k/M scaling) in the result values."""
    values: list[float] = []
    for row in result.get("rows", []):
        for v in row:
            if isinstance(v, bool):
                continue
            if isinstance(v, int | float):
                values.append(float(v))
            elif isinstance(v, str):
                m = re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?.*", v)
                if m:
                    values.extend(float(x) for x in m.groups() if x)
    values.append(float(result.get("row_count", 0)))
    checked, ungrounded = 0, []
    for txt in answer_texts:
        for tok in _NUM.findall(txt or ""):
            try:
                num, is_pct, mult = _parse_number(tok)
            except ValueError:
                continue
            if abs(num) < 10 and not is_pct and mult == 1.0 and float(num).is_integer():
                continue  # small integers (ranks, counts like "top 3") are not checked
            checked += 1
            target = num * mult
            candidates = [target, target / 100] if is_pct else [target]
            ok = False
            for c in candidates:
                tol = max(abs(c) * 0.006, 0.006 if is_pct else 0.51) if mult == 1.0 else abs(c) * 0.051
                if any(abs(v - c) <= tol or abs(abs(v) - abs(c)) <= tol for v in values):
                    ok = True
                    break
            if not ok:
                ungrounded.append(tok.strip())
    return {"numbers_checked": checked, "ungrounded_numbers": sorted(set(ungrounded)),
            "grounded": not ungrounded}


# ------------------------------------------------------------------------------ logging
def _log(engine: Engine, mode: str, question: str | None, generated: str | None, executed: str | None,
         status: str, reason: str | None, rows: int | None, latency_ms: float, model: str | None) -> None:
    try:
        with engine.begin() as conn:
            conn.execute(text("""INSERT INTO ops.ai_query_log (mode, question, generated_sql, executed_sql, status,
                rejection_reason, row_count, latency_ms, model)
                VALUES (:mode, :q, :g, :e, :s, :r, :n, :l, :m)"""),
                {"mode": mode, "q": (question or "")[:MAX_QUESTION_LENGTH], "g": generated, "e": executed,
                 "s": status, "r": (reason or None) and reason[:500], "n": rows, "l": int(latency_ms), "m": model})
    except Exception:  # audit logging must never break the request
        log.exception("Could not write ai_query_log")


# ------------------------------------------------------------------------------ workbench (no LLM)
def run_user_sql(engine: Engine, readonly_engine: Engine, settings: Settings, sql: str,
                 max_rows: int | None = None) -> dict:
    started = time.perf_counter()
    limit = min(max_rows or settings.ai_max_result_rows, settings.ai_max_result_rows)
    catalog = load_catalog(readonly_engine)
    try:
        q = validate_sql(sql, catalog.known_tables, limit)
    except SqlValidationError as exc:
        _log(engine, "workbench", None, sql, None, "rejected", exc.reason, None,
             (time.perf_counter() - started) * 1000, None)
        return {"status": "rejected", "error": {"code": exc.code, "message": exc.reason}}
    try:
        res = execute_validated(readonly_engine, q, settings.ai_query_timeout_seconds, limit)
    except QueryExecutionError as exc:
        _log(engine, "workbench", None, sql, q.safe_sql, "error", exc.reason, None,
             (time.perf_counter() - started) * 1000, None)
        return {"status": "error", "executed_sql": q.safe_sql, "error": {"code": exc.code, "message": exc.reason}}
    _log(engine, "workbench", None, sql, q.safe_sql, "success", None, res["row_count"],
         (time.perf_counter() - started) * 1000, None)
    return {"status": "success", "executed_sql": q.safe_sql, "tables": list(q.tables),
            "limit_applied": q.limit_was_added, **res}


# ------------------------------------------------------------------------------ deterministic summary
def _fmt(v: Any) -> str:
    if isinstance(v, bool) or v is None:
        return str(v)
    if isinstance(v, int):
        return f"{v:,d}"
    if isinstance(v, float):
        if v.is_integer() and abs(v) >= 1:
            return f"{v:,.0f}"
        return f"{v:,.2f}" if abs(v) >= 1 else f"{v:.4f}"
    return str(v)


def _numeric_columns(columns: list[str], rows: list[list]) -> list[int]:
    out = []
    for i in range(len(columns)):
        vals = [r[i] for r in rows if r[i] is not None]
        if vals and all(isinstance(v, int | float) and not isinstance(v, bool) for v in vals):
            out.append(i)
    return out


def summarise_result(columns: list[str], rows: list[list], row_count: int, truncated: bool) -> dict[str, Any]:
    """Plain-language summary computed in Python from the actual result: no model, no invented numbers."""
    if row_count == 0:
        return {"answer": "The query returned no rows, so the warehouse holds no data matching these conditions.",
                "key_findings": []}

    def describe(row: list) -> str:
        return "; ".join(f"{c} = {_fmt(v)}" for c, v in list(zip(columns, row, strict=False))[:8])

    if row_count == 1:
        return {"answer": f"Result: {describe(rows[0])}.",
                "key_findings": [{"statement": describe(rows[0]), "evidence": "the single row returned"}]}
    numeric = _numeric_columns(columns, rows)
    findings = [{"statement": describe(r), "evidence": f"row {i + 1} of the result"} for i, r in enumerate(rows[:5])]
    ranges = []
    for i in numeric[:3]:
        vals = [r[i] for r in rows if r[i] is not None]
        ranges.append(f"{columns[i]} ranges from {_fmt(min(vals))} to {_fmt(max(vals))}")
    more = " (result truncated at the row limit)" if truncated else ""
    answer = (f"The query returned {row_count:,d} rows{more}. First row, in the order the query specifies: "
              f"{describe(rows[0])}." + (f" Across the returned rows, {'; '.join(ranges)}." if ranges else ""))
    return {"answer": answer, "key_findings": findings}


# ------------------------------------------------------------------------------ natural language
def _data_bounds(readonly_engine: Engine) -> str:
    try:
        with readonly_engine.connect() as conn:
            lo, hi = conn.execute(text("SELECT min(order_date), max(order_date) FROM analytics.fact_orders")).one()
        return f"Order history in the warehouse runs from {lo} to {hi}."
    except Exception:  # noqa: BLE001 - the prompt still works without it
        return ""


def _plan(call: Any, question: str, catalog_text: str, context_text: str, previous_error: str | None,
          previous_sql: str | None) -> SqlPlan:
    prompt = f"Tables:\n{catalog_text}\n\n{context_text}Question: {question}"
    if previous_error:
        prompt += (f"\n\nYour previous query was rejected or failed.\nQuery: {previous_sql}\nError: {previous_error}\n"
                   "Write a corrected query that follows the rules.")
    raw = call("repair" if previous_error else "plan", SQL_SYSTEM, prompt, SQL_SCHEMA)
    try:
        return SqlPlan.model_validate(raw)
    except ValidationError as exc:
        raise ProviderError("The model returned a malformed SQL plan") from exc


def _context_text(readonly_engine: Engine, context: dict | None) -> str:
    parts = [_data_bounds(readonly_engine)]
    if context:
        active = {k: v for k, v in context.items() if v not in (None, [], "")}
        if active:
            parts.append("Dashboard filters the user has selected (apply them when relevant): "
                         + json.dumps(active, default=str) + ".")
    text_ = " ".join(p for p in parts if p)
    return f"Context: {text_}\n\n" if text_ else ""


def ask(engine: Engine, readonly_engine: Engine, settings: Settings, provider: LLMProvider, question: str,
        context: dict | None = None, use_cache: bool = True, cancelled=None) -> dict[str, Any]:
    """One provider request per question in the normal case (plus at most ``ai_max_repair_attempts``
    when the guard or the database rejects the SQL). The explanation is computed in Python."""
    started = time.perf_counter()
    budget = usage.RequestBudget(started, started + settings.ai_request_deadline_s, cancelled)
    budget.remaining()
    question = (question or "").strip()
    if not question:
        return {"status": "rejected", "error": {"code": "empty", "message": "Please enter a question."}}
    if len(question) > MAX_QUESTION_LENGTH:
        return {"status": "rejected", "error": {"code": "too_long",
                                                "message": f"Questions are limited to {MAX_QUESTION_LENGTH} characters."}}
    version = usage.data_version(engine)
    key = usage.cache_key(question, provider.model, version, context)
    caching = use_cache and settings.ai_cache_ttl_hours > 0
    def compute():
        if caching:
            hit = usage.cache_get(engine, key)
            if hit is not None:
                usage.record_cache_hit(engine, provider.name, provider.model)
                return {**hit, "cached": True, "provider_requests": 0}
        return _ask_uncached(engine, readonly_engine, settings, provider, question, context, version, key, budget)

    response = usage.single_flight(key, budget, compute)
    if response.get("deduplicated"):
        usage.record_cache_hit(engine, provider.name, provider.model)
    return response


def _ask_uncached(engine: Engine, readonly_engine: Engine, settings: Settings, provider: LLMProvider, question: str,
                  context: dict | None, version: str, key: str, budget: usage.RequestBudget) -> dict[str, Any]:
    started = budget.started

    def call(purpose: str, system: str, prompt: str, schema: dict | None) -> dict:
        return usage.call_provider(engine, settings, provider, purpose, system, prompt, schema, budget)

    catalog = load_catalog(readonly_engine)
    context_text = _context_text(readonly_engine, context)
    limit = settings.ai_max_result_rows
    attempts: list[dict] = []
    error: str | None = None
    plan: SqlPlan | None = None
    validated = None
    result = None
    requests = 0
    for _ in range(1 + settings.ai_max_repair_attempts):
        plan = _plan(call, question, catalog.prompt_text(), context_text, error, plan.sql if plan else None)
        requests = budget.calls
        if not plan.answerable:
            _log(engine, "nl", question, None, None, "unanswerable", plan.reason, None,
                 (time.perf_counter() - started) * 1000, provider.model)
            out = {"status": "unanswerable", "message": plan.reason or "The question cannot be answered from the "
                   "available data.", "model": provider.model, "response_id": key, "provider_requests": requests,
                   "cached": False}
            usage.cache_put(engine, settings, key, question, version, provider.model, out)
            return out
        try:
            validated = validate_sql(plan.sql, catalog.known_tables, limit)
            result = execute_validated(readonly_engine, validated, min(settings.ai_query_timeout_seconds, budget.remaining()), limit)
            break
        except (SqlValidationError, QueryExecutionError) as exc:
            error = f"{exc.code}: {exc.reason}"
            attempts.append({"sql": plan.sql, "error": error})
            validated, result = None, None
    if result is None or validated is None or plan is None:
        _log(engine, "nl", question, plan.sql if plan else None, None, "rejected", error, None,
             (time.perf_counter() - started) * 1000, provider.model)
        return {"status": "failed", "message": "A safe, valid query could not be produced for this question.",
                "attempts": attempts, "model": provider.model, "provider_requests": requests, "cached": False}

    summary = summarise_result(result["columns"], result["rows"], result["row_count"], result["truncated"])
    grounding = grounding_check([summary["answer"]] + [f["statement"] for f in summary["key_findings"]], result)
    latency = (time.perf_counter() - started) * 1000
    _log(engine, "nl", question, plan.sql, validated.safe_sql, "success", None, result["row_count"], latency,
         provider.model)
    out = {
        "status": "success", "model": provider.model, "question": question, "response_id": key,
        "explanation_mode": "deterministic",
        "answer": summary["answer"], "key_findings": summary["key_findings"], "hypotheses": [],
        "caveats": ["The SQL was written by an AI model and checked by the SQL guard; confirm it matches your intent.",
                    "The summary is computed from the query result by the application, not by the AI model.",
                    "Data is synthetic demonstration data."],
        "suggested_followups": [],
        "evidence": {"sql": validated.safe_sql, "approach": plan.approach, "tables": list(validated.tables),
                     "result": result},
        "grounding": grounding, "repair_attempts": attempts, "latency_ms": round(latency, 1),
        "provider_requests": requests, "cached": False, "explanation": None,
    }
    usage.cache_put(engine, settings, key, question, version, provider.model, out)
    return out


def explain(engine: Engine, settings: Settings, provider: LLMProvider, response_id: str) -> dict[str, Any]:
    """Optional, user-triggered second request: an AI-written interpretation of a result already shown.
    The model sees only the stored question, SQL and result; its numbers are checked for grounding."""
    started = time.perf_counter()
    budget = usage.RequestBudget(started, started + settings.ai_request_deadline_s)
    return usage.single_flight("explain:" + response_id, budget,
                               lambda: _explain(engine, settings, provider, response_id, budget))


def _explain(engine, settings, provider, response_id, budget):
    stored = usage.cache_load_any(engine, response_id)
    if not stored or stored.get("status") != "success":
        raise LookupError("This answer is no longer available. Ask the question again.")
    if stored.get("explanation"):
        usage.record_cache_hit(engine, provider.name, provider.model)
        return {**stored["explanation"], "cached": True, "provider_requests": 0}
    result = stored["evidence"]["result"]
    preview = {"columns": result["columns"], "rows": result["rows"][:MAX_ROWS_TO_LLM], "row_count": result["row_count"],
               "truncated": result["truncated"] or result["row_count"] > MAX_ROWS_TO_LLM}
    raw = usage.call_provider(
        engine, settings, provider, "explain", ANSWER_SYSTEM,
        f"Question: {stored['question']}\nSQL used: {stored['evidence']['sql']}\nApproach: {stored['evidence']['approach']}\n"
        f"Result (JSON): {json.dumps(preview, default=str)}", ANSWER_SCHEMA, budget)
    try:
        interp = Interpretation.model_validate(raw)
    except ValidationError as exc:
        raise ProviderError("The model returned a malformed answer") from exc
    grounding = grounding_check([interp.answer] + [f.statement for f in interp.key_findings], preview)
    explanation = {"answer": interp.answer, "key_findings": [f.model_dump() for f in interp.key_findings],
                   "hypotheses": interp.hypotheses, "caveats": interp.caveats + [
                       "Written by an AI model from the query result; verify before acting."],
                   "suggested_followups": interp.suggested_followups, "grounding": grounding, "model": provider.model}
    usage.cache_put(engine, settings, response_id, stored["question"], "explained", provider.model,
                    {**stored, "explanation": explanation})
    return {**explanation, "cached": False, "provider_requests": budget.calls}


# ------------------------------------------------------------------------------ local fallback
_STOP = {"the", "a", "an", "of", "in", "by", "for", "and", "or", "to", "with", "what", "which", "how", "is", "are",
         "was", "were", "did", "does", "do", "on", "per", "vs", "compared", "than", "had", "have", "show", "me"}


def suggest_library_queries(question: str, limit: int = 3) -> list[dict]:
    """Keyword match against the curated SQL library: an AI-free path to a related, tested analysis."""
    from app.analytics.sql_library import list_queries

    words = {w for w in re.findall(r"[a-z]+", (question or "").lower()) if len(w) > 2 and w not in _STOP}
    if not words:
        return []
    scored = []
    for q in list_queries():
        hay = f"{q['title']} {q['question']} {q['category']}".lower()
        score = sum(1 for w in words if w in hay or w.rstrip("s") in hay)
        if score:
            scored.append((score, q))
    scored.sort(key=lambda x: -x[0])
    return [{"id": q["id"], "title": q["title"], "category": q["category"]} for _, q in scored[:limit]]
