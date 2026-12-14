"""In-process cache for expensive, deterministic analytics results (KPIs, root-cause analysis).

Keys include the warehouse build (the latest successful pipeline run), so a refresh of the data
makes every earlier entry unreachable: results are never staler than the data. Entries also expire
after ``ANALYTICS_CACHE_TTL_S`` and the cache holds at most ``_MAX`` entries (least recently used out).
Each API instance has its own cache; nothing user-specific is stored.
"""

from __future__ import annotations

import json
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

_MAX = 256
_lock = threading.Lock()
_entries: OrderedDict[str, tuple[float, Any]] = OrderedDict()
stats = {"hits": 0, "misses": 0}


def _data_version(engine: Engine) -> str:
    with engine.connect() as conn:
        row = conn.execute(text("""SELECT run_id FROM ops.pipeline_runs WHERE status = 'success'
                                   ORDER BY finished_at DESC NULLS LAST LIMIT 1""")).first()
    return str(row[0]) if row else "unversioned"


def cached(engine: Engine, name: str, params: dict, ttl_s: float, compute: Callable[[], Any]) -> Any:
    if ttl_s <= 0:
        return compute()
    key = f"{name}|{_data_version(engine)}|{json.dumps(params, sort_keys=True, default=str)}"
    now = time.monotonic()
    with _lock:
        hit = _entries.get(key)
        if hit and hit[0] > now:
            _entries.move_to_end(key)
            stats["hits"] += 1
            return hit[1]
    value = compute()
    with _lock:
        stats["misses"] += 1
        _entries[key] = (now + ttl_s, value)
        _entries.move_to_end(key)
        while len(_entries) > _MAX:
            _entries.popitem(last=False)
    return value


def clear() -> None:
    with _lock:
        _entries.clear()
