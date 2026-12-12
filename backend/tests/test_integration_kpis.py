from datetime import date

import pytest
from sqlalchemy import text

from app.analytics.filters import AnalyticsFilters
from app.analytics.kpi_engine import compute_kpis

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def engine():
    from app.database.session import get_engine

    return get_engine()


def _bounds(engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT MIN(order_date), MAX(order_date) FROM analytics.fact_orders")).one()


def test_net_sales_matches_direct_sql(engine):
    _, hi = _bounds(engine)
    start = date(hi.year, 1, 1)
    f = AnalyticsFilters(start_date=start, end_date=hi)
    kpis = {k["id"]: k for k in compute_kpis(engine, f)["kpis"]}
    with engine.connect() as conn:
        direct = conn.execute(text("""SELECT SUM(net_sales), COUNT(DISTINCT order_id) FROM analytics.fact_sales
                                      WHERE is_revenue_order AND order_date BETWEEN :s AND :e"""), {"s": start, "e": hi}).one()
    assert kpis["net_sales"]["value"] == pytest.approx(float(direct[0]), rel=1e-9)
    assert kpis["orders"]["value"] == direct[1]
    assert kpis["average_order_value"]["value"] == pytest.approx(float(direct[0]) / direct[1], rel=1e-9)


def test_region_filter_partitions_net_sales(engine):
    _, hi = _bounds(engine)
    f_all = AnalyticsFilters(start_date=date(hi.year, 1, 1), end_date=hi)
    total = next(k for k in compute_kpis(engine, f_all, ["net_sales"])["kpis"])["value"]
    with engine.connect() as conn:
        regions = [r[0] for r in conn.execute(text("SELECT DISTINCT region FROM analytics.dim_geography"))]
    parts = 0.0
    for r in regions:
        f = AnalyticsFilters(start_date=f_all.start_date, end_date=hi, regions=[r])
        parts += next(k for k in compute_kpis(engine, f, ["net_sales"])["kpis"])["value"] or 0
    assert parts == pytest.approx(total, rel=1e-9)


def test_unsupported_filter_returns_none_with_note(engine):
    f = AnalyticsFilters(categories=["Electronics"])
    k = next(k for k in compute_kpis(engine, f, ["marketing_spend"])["kpis"])
    assert k["value"] is None and "categories" in k["note"]


def test_rates_are_bounded(engine):
    for k in compute_kpis(engine, AnalyticsFilters())["kpis"]:
        if k["unit"] == "percent" and k["value"] is not None and k["id"] not in ("net_sales_growth", "net_sales_yoy_growth"):
            assert -1 <= k["value"] <= 1, k["id"]
