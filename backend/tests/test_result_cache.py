"""Analytics result cache: keyed by warehouse build and parameters, TTL and size bounded."""

import pytest

from app.analytics import result_cache as rc


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    rc.clear()
    version = {"v": "run-1"}
    monkeypatch.setattr(rc, "_data_version", lambda engine: version["v"])
    yield version
    rc.clear()


def test_hit_miss_and_params(fresh):
    calls = []
    f = lambda: calls.append(1) or len(calls)  # noqa: E731
    assert rc.cached(None, "kpis", {"a": 1}, 60, f) == 1
    assert rc.cached(None, "kpis", {"a": 1}, 60, f) == 1  # hit
    assert rc.cached(None, "kpis", {"a": 2}, 60, f) == 2  # other parameters
    assert rc.cached(None, "rca", {"a": 1}, 60, f) == 3  # other result type


def test_new_warehouse_build_is_never_served_stale(fresh):
    n = iter(range(10))
    assert rc.cached(None, "kpis", {}, 60, lambda: next(n)) == 0
    fresh["v"] = "run-2"
    assert rc.cached(None, "kpis", {}, 60, lambda: next(n)) == 1


def test_ttl_and_disable(monkeypatch):
    n = iter(range(10))
    clock = {"t": 1000.0}
    monkeypatch.setattr(rc.time, "monotonic", lambda: clock["t"])
    assert rc.cached(None, "k", {}, 10, lambda: next(n)) == 0
    clock["t"] += 11
    assert rc.cached(None, "k", {}, 10, lambda: next(n)) == 1  # expired
    assert rc.cached(None, "k", {}, 0, lambda: next(n)) == 2  # ttl 0 = no caching
    assert rc.cached(None, "k", {}, 0, lambda: next(n)) == 3


def test_size_is_bounded(monkeypatch):
    monkeypatch.setattr(rc, "_MAX", 5)
    for i in range(20):
        rc.cached(None, "k", {"i": i}, 60, lambda i=i: i)
    assert len(rc._entries) == 5
