"""Executes guard-validated SQL as the read-only role, inside a read-only transaction,
with a statement timeout and a row cap."""

from __future__ import annotations

import datetime as dt
import decimal
import time
import uuid

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from app.ai.sql_guard import ValidatedQuery


class QueryExecutionError(RuntimeError):
    def __init__(self, reason: str, code: str):
        super().__init__(reason)
        self.reason = reason
        self.code = code


def _jsonable(v):
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, dt.datetime | dt.date):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, bytes | memoryview):
        return "<binary>"
    return v


def execute_validated(readonly_engine: Engine, q: ValidatedQuery, timeout_s: float, max_rows: int) -> dict:
    started = time.perf_counter()
    try:
        with readonly_engine.connect() as conn, conn.begin():
            conn.execute(text("SET TRANSACTION READ ONLY"))
            conn.execute(text(f"SET LOCAL statement_timeout = {max(1, int(timeout_s * 1000))}"))
            result = conn.execute(text(q.safe_sql.replace(":", r"\:")))
            columns = list(result.keys())
            rows = [[_jsonable(v) for v in r] for r in result.fetchmany(max_rows + 1)]
    except DBAPIError as exc:
        sqlstate = getattr(exc.orig, "sqlstate", None)
        if sqlstate == "57014":
            raise QueryExecutionError(f"Query exceeded the {timeout_s}s time limit", "timeout") from exc
        if sqlstate in ("42501",):
            raise QueryExecutionError("Permission denied for the read-only analyst role", "permission_denied") from exc
        if sqlstate == "25006":
            raise QueryExecutionError("Write operations are not permitted", "read_only_violation") from exc
        # Database messages are about the query (unknown column etc.) and help the user fix it.
        diag = getattr(exc.orig, "diag", None)
        primary = getattr(diag, "message_primary", None) or "Query failed"
        raise QueryExecutionError(primary[:300], "execution_error") from exc
    truncated = len(rows) > max_rows
    return {"columns": columns, "rows": rows[:max_rows], "row_count": min(len(rows), max_rows),
            "truncated": truncated, "elapsed_ms": round((time.perf_counter() - started) * 1000, 1)}
