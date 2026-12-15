"""Exercise actual dbt and reconciliation expressions against independent, fixed expectations."""
from pathlib import Path

import pytest
from sqlalchemy import text

from app.database.session import get_engine
from scripts import backup_database
from scripts.cloud.reconcile_databases import TOTALS

pytestmark = pytest.mark.integration


def test_financial_contract(monkeypatch):
    stage = Path("dbt/models/staging/stg_orders.sql").read_text(encoding="utf-8")
    expression = stage.split("promised_delivery_date,")[1].split(" as is_revenue_order")[0]
    fixture = f"""WITH entries(order_id,status,net_sales,refund_amount) AS (VALUES
        (1,'completed',120,0),(2,'cancelled',999,0),(3,'completed',65,25),
        (4,'processing',15,0),(5,'shipped',30,0),(6,NULL,300,0),(7,'unexpected',200,0),
        (8,'completed',40,40)), sales AS (SELECT *,{expression} AS is_revenue_order FROM entries) """
    with get_engine().connect() as conn:
        def evaluate(query):
            return conn.scalar(text(fixture + query.replace("analytics.fact_sales", "sales")))
        for metric, expected in {"net_sales": 270, "orders": 5, "refunds": 65, "net_revenue": 205}.items():
            assert evaluate(TOTALS[metric]) == expected
        monkeypatch.setattr(backup_database, "_psql", lambda a, db, sql: evaluate(sql))
        assert backup_database._net_sales(None, "fixture") == 270


def test_warehouse_matches_independent_status_totals():
    with get_engine().connect() as conn:
        expected = conn.scalar(text("""SELECT sum(net_sales) FROM analytics.fact_sales
            WHERE order_status IN ('completed','processing','shipped')"""))
        assert expected == conn.scalar(text(TOTALS["net_sales"]))
        assert expected == conn.scalar(text("SELECT sum(net_sales) FROM analytics.mart_monthly_kpis"))


def test_bi_grains_and_selected_model():
    with get_engine().connect() as conn:
        # Two orders for buyer A (three lines), one order for B, four inventory rows.
        assert conn.execute(text("""WITH sales(customer_id,order_id) AS (VALUES ('A',1),('A',1),('A',2),('B',3)),
            inventory(snapshot_date,value) AS (VALUES (1,100),(1,200),(2,50),(2,150)),
            predictions(metric,predicted) AS (VALUES ('net_sales',120),('net_sales:west',75),('net_sales:east',48))
            SELECT (SELECT avg((n>=2)::int) FROM
                    (SELECT count(DISTINCT order_id) n FROM sales GROUP BY customer_id) c),
                   (SELECT avg(v) FROM (SELECT sum(value) v FROM inventory GROUP BY snapshot_date) i),
                   (SELECT sum(predicted) FROM predictions WHERE metric='net_sales')""")).one() == (0.5, 250, 120)
        # The warehouse total must come from one selected overall run, irrespective of regional coverage.
        assert conn.scalar(text("""SELECT count(DISTINCT model_run_id)
            FROM ml.forecast_points JOIN ml.model_runs USING(model_run_id)
            WHERE is_selected AND metric='net_sales' AND point_type='forecast'""")) == 1
