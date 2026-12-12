"""Defence in depth: even SQL that slipped past the guard cannot write or read restricted data."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.ai import analyst
from app.ai.executor import QueryExecutionError, execute_validated
from app.ai.sql_guard import ValidatedQuery

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def engines():
    from app.core.config import get_settings
    from app.database.session import get_engine, get_readonly_engine

    return get_engine(), get_readonly_engine(), get_settings()


def test_readonly_role_cannot_write(engines):
    _, ro, _ = engines
    with ro.connect() as conn, pytest.raises(DBAPIError):
        conn.execute(text("CREATE TABLE analytics.should_not_exist (x int)"))


def test_readonly_role_cannot_read_raw_or_ops(engines):
    _, ro, _ = engines
    for sql in ("SELECT count(*) FROM raw.orders", "SELECT count(*) FROM ops.pipeline_runs"):
        with ro.connect() as conn, pytest.raises(DBAPIError):
            conn.execute(text(sql))


def test_executor_enforces_timeout_even_if_guard_bypassed(engines):
    _, ro, _ = engines
    q = ValidatedQuery("x", "SELECT pg_sleep(5)", (), 10, False)  # deliberately not validated
    with pytest.raises(QueryExecutionError) as exc:
        execute_validated(ro, q, timeout_s=1, max_rows=10)
    assert exc.value.code == "timeout"


def test_executor_blocks_writes_even_if_guard_bypassed(engines):
    _, ro, _ = engines
    q = ValidatedQuery("x", "DELETE FROM analytics.dim_date", (), 10, False)
    with pytest.raises(QueryExecutionError) as exc:
        execute_validated(ro, q, timeout_s=5, max_rows=10)
    assert exc.value.code in {"read_only_violation", "permission_denied"}


def test_workbench_rejects_and_logs(engines):
    eng, ro, settings = engines
    out = analyst.run_user_sql(eng, ro, settings, "SELECT * FROM raw.customers")
    assert out["status"] == "rejected"
    with eng.connect() as conn:
        last = conn.execute(text("SELECT status, rejection_reason FROM ops.ai_query_log ORDER BY id DESC LIMIT 1")).one()
    assert last.status == "rejected" and "raw" in last.rejection_reason


class FakeProvider:
    """Scripted LLM: first proposes malicious SQL, then a valid query, then an answer."""

    name = "fake"
    model = "fake-model"

    def __init__(self, plans, answer):
        self.plans = list(plans)
        self.answer = answer
        self.prompts = []

    def generate_json(self, system, prompt, response_schema=None):
        self.prompts.append(prompt)
        if "Write ONE read-only PostgreSQL" in system:
            return self.plans.pop(0)
        return self.answer


def test_analyst_repairs_after_guard_rejection_and_grounds_answer(engines):
    eng, ro, settings = engines
    with eng.connect() as conn:
        total = float(conn.execute(text("SELECT ROUND(SUM(net_sales), 2) FROM analytics.fact_sales WHERE is_revenue_order")).scalar())
    provider = FakeProvider(
        plans=[{"answerable": True, "reason": "", "approach": "x", "sql": "DROP TABLE analytics.fact_sales"},
               {"answerable": True, "reason": "", "approach": "sum",
                "sql": "SELECT ROUND(SUM(net_sales), 2) AS total FROM analytics.fact_sales WHERE is_revenue_order"}],
        answer={"answer": f"Total net sales were ${total:,.2f}.", "key_findings": [], "hypotheses": [], "caveats": [],
                "suggested_followups": []})
    out = analyst.ask(eng, ro, settings, provider, "What were total net sales?")
    assert out["status"] == "success"
    assert out["repair_attempts"][0]["error"].startswith("not_select")
    assert "rejected" in provider.prompts[1]  # the error was fed back
    assert out["grounding"]["grounded"] is True
    assert out["evidence"]["result"]["rows"][0][0] == pytest.approx(total)


def test_analyst_flags_invented_numbers(engines):
    eng, ro, settings = engines
    provider = FakeProvider(
        plans=[{"answerable": True, "reason": "", "approach": "count", "sql": "SELECT COUNT(*) AS n FROM analytics.dim_geography"}],
        answer={"answer": "There are 9,999 countries and revenue grew 87%.", "key_findings": [], "hypotheses": [],
                "caveats": [], "suggested_followups": []})
    out = analyst.ask(eng, ro, settings, provider, "How many countries?")
    assert out["grounding"]["grounded"] is False
    assert "9,999" in out["grounding"]["ungrounded_numbers"]


def test_analyst_unanswerable_and_persistent_failure(engines):
    eng, ro, settings = engines
    p1 = FakeProvider([{"answerable": False, "reason": "No weather data", "approach": "", "sql": ""}], {})
    assert analyst.ask(eng, ro, settings, p1, "Will it rain?")["status"] == "unanswerable"
    bad = {"answerable": True, "reason": "", "approach": "", "sql": "SELECT * FROM raw.orders"}
    p2 = FakeProvider([bad, bad], {})
    out = analyst.ask(eng, ro, settings, p2, "Show raw orders")
    assert out["status"] == "failed" and len(out["attempts"]) == 2
