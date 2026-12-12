"""AI analyst: question -> SQL plan (LLM) -> guard -> read-only execution -> grounded answer (LLM).

Security does not depend on the prompt. The LLM only proposes SQL text; ``sql_guard`` validates
it, and ``executor`` runs it as a read-only role with a timeout and row cap. The interpretation
step only sees the query result. Numbers in the answer are checked against the result; any that
cannot be traced back are reported as ungrounded.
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
- The data is SYNTHETIC (simulated) and runs from 2022-01-01 to the latest order date; for "last month"/"recent"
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


# ------------------------------------------------------------------------------ natural language
def _plan(provider: LLMProvider, question: str, catalog_text: str, previous_error: str | None,
          previous_sql: str | None) -> SqlPlan:
    prompt = f"Tables:\n{catalog_text}\n\nQuestion: {question}"
    if previous_error:
        prompt += (f"\n\nYour previous query was rejected or failed.\nQuery: {previous_sql}\nError: {previous_error}\n"
                   "Write a corrected query that follows the rules.")
    raw = provider.generate_json(SQL_SYSTEM, prompt, SQL_SCHEMA)
    try:
        return SqlPlan.model_validate(raw)
    except ValidationError as exc:
        raise ProviderError("The model returned a malformed SQL plan") from exc


def ask(engine: Engine, readonly_engine: Engine, settings: Settings, provider: LLMProvider, question: str) -> dict[str, Any]:
    started = time.perf_counter()
    question = (question or "").strip()
    if not question:
        return {"status": "rejected", "error": {"code": "empty", "message": "Please enter a question."}}
    if len(question) > MAX_QUESTION_LENGTH:
        return {"status": "rejected", "error": {"code": "too_long",
                                                "message": f"Questions are limited to {MAX_QUESTION_LENGTH} characters."}}
    catalog = load_catalog(readonly_engine)
    limit = settings.ai_max_result_rows
    attempts: list[dict] = []
    error: str | None = None
    plan: SqlPlan | None = None
    validated = None
    result = None
    for _ in range(2):  # one repair attempt
        plan = _plan(provider, question, catalog.prompt_text(), error, plan.sql if plan else None)
        if not plan.answerable:
            _log(engine, "nl", question, None, None, "unanswerable", plan.reason, None,
                 (time.perf_counter() - started) * 1000, provider.model)
            return {"status": "unanswerable", "message": plan.reason or "The question cannot be answered from the "
                    "available data.", "model": provider.model}
        try:
            validated = validate_sql(plan.sql, catalog.known_tables, limit)
            result = execute_validated(readonly_engine, validated, settings.ai_query_timeout_seconds, limit)
            break
        except (SqlValidationError, QueryExecutionError) as exc:
            error = f"{exc.code}: {exc.reason}"
            attempts.append({"sql": plan.sql, "error": error})
            validated, result = None, None
    if result is None or validated is None or plan is None:
        _log(engine, "nl", question, plan.sql if plan else None, None, "rejected", error, None,
             (time.perf_counter() - started) * 1000, provider.model)
        return {"status": "failed", "message": "A safe, valid query could not be produced for this question.",
                "attempts": attempts, "model": provider.model}

    preview = {"columns": result["columns"], "rows": result["rows"][:MAX_ROWS_TO_LLM],
               "row_count": result["row_count"], "truncated": result["truncated"] or result["row_count"] > MAX_ROWS_TO_LLM}
    raw = provider.generate_json(
        ANSWER_SYSTEM,
        f"Question: {question}\nSQL used: {validated.safe_sql}\nApproach: {plan.approach}\n"
        f"Result (JSON): {json.dumps(preview, default=str)}",
        ANSWER_SCHEMA)
    try:
        interp = Interpretation.model_validate(raw)
    except ValidationError as exc:
        raise ProviderError("The model returned a malformed answer") from exc
    grounding = grounding_check([interp.answer] + [f.statement for f in interp.key_findings], preview)
    latency = (time.perf_counter() - started) * 1000
    _log(engine, "nl", question, plan.sql, validated.safe_sql, "success", None, result["row_count"], latency,
         provider.model)
    return {
        "status": "success", "model": provider.model, "question": question,
        "answer": interp.answer, "key_findings": [f.model_dump() for f in interp.key_findings],
        "hypotheses": interp.hypotheses,
        "caveats": interp.caveats + ["Answer generated by an AI model from the query result below; verify before acting.",
                                     "Data is synthetic demonstration data."],
        "suggested_followups": interp.suggested_followups,
        "evidence": {"sql": validated.safe_sql, "approach": plan.approach, "tables": list(validated.tables),
                     "result": result},
        "grounding": grounding, "repair_attempts": attempts, "latency_ms": round(latency, 1),
    }
