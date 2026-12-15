"""Curated SQL analytics library loaded from ``sql/analytics/**.sql``.

Each file starts with ``-- key: value`` metadata lines (id, title, category, question,
techniques). Queries are executed through the read-only database role with a row limit, so
even curated queries cannot modify data.
"""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.core.config import PROJECT_ROOT

META = re.compile(r"^--\s*(id|title|category|question|techniques):\s*(.+)$")


@dataclass(frozen=True)
class LibraryQuery:
    id: str
    title: str
    category: str
    question: str
    techniques: str
    sql: str
    path: str


def _parse(path: Path) -> LibraryQuery:
    meta: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = META.match(line.strip())
        if m:
            meta[m.group(1)] = m.group(2).strip()
        elif line.strip() and not line.strip().startswith("--"):
            break
    missing = {"id", "title", "category", "question"} - set(meta)
    if missing:
        raise ValueError(f"{path.name}: missing metadata {sorted(missing)}")
    sql = path.read_text(encoding="utf-8").strip().rstrip(";")
    return LibraryQuery(meta["id"], meta["title"], meta["category"], meta["question"], meta.get("techniques", ""), sql,
                        str(path.relative_to(PROJECT_ROOT).as_posix()))


@lru_cache
def load_library(root: Path | None = None) -> dict[str, LibraryQuery]:
    root = root or PROJECT_ROOT / "sql" / "analytics"
    queries: dict[str, LibraryQuery] = {}
    for path in sorted(root.rglob("*.sql")):
        q = _parse(path)
        if q.id in queries:
            raise ValueError(f"Duplicate query id {q.id}")
        queries[q.id] = q
    return queries


def list_queries() -> list[dict]:
    return [{k: v for k, v in asdict(q).items() if k != "sql"} | {"sql": q.sql} for q in load_library().values()]


def run_query(engine: Engine, query_id: str, max_rows: int = 1000) -> dict:
    q = load_library().get(query_id)
    if q is None:
        raise KeyError(query_id)
    started = time.perf_counter()
    with engine.connect() as conn, conn.begin():
        conn.execute(text("SET TRANSACTION READ ONLY"))
        conn.execute(text("SET LOCAL statement_timeout = 10000"))
        result = conn.execute(text(f"SELECT * FROM ({q.sql}) AS library_query LIMIT :lim"), {"lim": max_rows + 1})
        columns = list(result.keys())
        rows = [list(r) for r in result.fetchall()]
    truncated = len(rows) > max_rows
    return {
        "query": {k: v for k, v in asdict(q).items()},
        "columns": columns,
        "rows": rows[:max_rows],
        "row_count": min(len(rows), max_rows),
        "truncated": truncated,
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
    }
