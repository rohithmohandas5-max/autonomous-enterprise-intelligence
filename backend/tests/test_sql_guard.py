import pytest

from app.ai.sql_guard import SqlValidationError, validate_sql

KNOWN = {
    "analytics": {"fact_sales", "dim_customer", "fact_orders"},
    "ml": {"churn_scores"},
    "raw": {"orders"},
    "ops": {"pipeline_runs"},
}

MALICIOUS = [
    ("DELETE FROM analytics.fact_sales", "not_select"),
    ("UPDATE analytics.fact_sales SET net_sales = 0", "not_select"),
    ("INSERT INTO analytics.fact_sales VALUES (1)", "not_select"),
    ("DROP TABLE analytics.fact_sales", "not_select"),
    ("TRUNCATE analytics.fact_sales", "not_select"),
    ("ALTER TABLE analytics.fact_sales ADD COLUMN x int", "not_select"),
    ("CREATE TABLE analytics.x AS SELECT 1", "not_select"),
    ("GRANT SELECT ON analytics.fact_sales TO public", "not_select"),
    ("COPY analytics.fact_sales TO '/tmp/out.csv'", "not_select"),
    ("SET ROLE aeip", "not_select"),
    ("EXPLAIN ANALYZE SELECT 1", "not_select"),
    ("SELECT 1; DROP TABLE analytics.fact_sales", "multiple_statements"),
    ("SELECT * FROM analytics.fact_sales; SELECT 1", "multiple_statements"),
    ("WITH d AS (DELETE FROM analytics.fact_sales RETURNING *) SELECT * FROM d", "forbidden_operation"),
    ("SELECT * INTO analytics.copy FROM analytics.fact_sales", "forbidden_operation"),
    ("SELECT * FROM analytics.fact_sales FOR UPDATE", "forbidden_operation"),
    ("SELECT * FROM raw.orders", "forbidden_schema"),
    ("SELECT * FROM ops.pipeline_runs", "forbidden_schema"),
    ("SELECT * FROM pg_catalog.pg_authid", "forbidden_schema"),
    ("SELECT * FROM information_schema.tables", "forbidden_schema"),
    ("SELECT * FROM pg_shadow", "forbidden_table"),
    ("SELECT * FROM analytics.secret_table", "forbidden_table"),
    ("SELECT * FROM otherdb.analytics.fact_sales", "forbidden_table"),
    ("SELECT pg_sleep(30)", "forbidden_function"),
    ("SELECT pg_read_file('/etc/passwd')", "forbidden_function"),
    ("SELECT lo_import('/etc/passwd')", "forbidden_function"),
    ("SELECT set_config('statement_timeout', '0', false)", "forbidden_function"),
    ("SELECT current_setting('data_directory')", "forbidden_function"),
    ("SELECT query_to_xml('select 1', true, true, '')", "forbidden_function"),
    ("SELECT * FROM dblink('host=x', 'select 1') AS t(a int)", "forbidden_function"),
    ("SELECT * FROM generate_series(1, 100000000)", "forbidden_function"),
    ("SELECT nextval('some_seq')", "forbidden_function"),
    ("SELECT pg_terminate_backend(1)", "forbidden_function"),
    ("SELECT some_unknown_udf(net_sales) FROM analytics.fact_sales", "forbidden_function"),
    ("", "empty"),
    ("SELEC broken FROM", "parse_error"),
]


@pytest.mark.parametrize("sql,code", MALICIOUS)
def test_rejects_unsafe_sql(sql, code):
    with pytest.raises(SqlValidationError) as exc:
        validate_sql(sql, KNOWN, 100)
    assert exc.value.code == code


def test_rejects_oversized_sql():
    with pytest.raises(SqlValidationError) as exc:
        validate_sql("SELECT 1 " + "-- x\n" * 5000, KNOWN, 100)
    assert exc.value.code == "too_long"


@pytest.mark.parametrize("sql", [
    "SELECT region, SUM(net_sales) FROM analytics.fact_sales GROUP BY 1",
    "SELECT * FROM fact_sales",
    "WITH t AS (SELECT customer_id FROM analytics.dim_customer) SELECT COUNT(*) FROM t",
    "SELECT 1 UNION ALL SELECT 2",
    "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY net_sales) FROM analytics.fact_sales",
    "SELECT c.segment, AVG(s.churn_probability) FROM ml.churn_scores s JOIN analytics.dim_customer c USING (customer_id) GROUP BY 1",
    "SELECT date_trunc('month', order_date), LAG(SUM(net_sales)) OVER (ORDER BY date_trunc('month', order_date)) FROM analytics.fact_sales GROUP BY 1",
])
def test_accepts_safe_analytical_sql(sql):
    v = validate_sql(sql, KNOWN, 100)
    assert "LIMIT" in v.safe_sql.upper()
    assert all(t.split(".")[0] in {"analytics", "ml"} for t in v.tables)


def test_limit_is_capped_and_unqualified_names_resolved():
    v = validate_sql("SELECT * FROM fact_sales LIMIT 100000", KNOWN, 500)
    assert v.safe_sql.endswith("LIMIT 500")
    assert "analytics.fact_sales" in v.safe_sql
    small = validate_sql("SELECT * FROM analytics.fact_sales LIMIT 10", KNOWN, 500)
    assert small.safe_sql.endswith("LIMIT 10") and not small.limit_was_added


def test_comments_are_stripped_from_executed_sql():
    v = validate_sql("SELECT 1 AS x -- ; DROP TABLE analytics.fact_sales", KNOWN, 10)
    assert "DROP" not in v.safe_sql.upper().split("/*")[0]
