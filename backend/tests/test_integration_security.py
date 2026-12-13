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
    """Scripted LLM: proposes SQL plans in order, and returns ``answer`` for explanation requests."""

    name = "fake"
    model = "fake-model"

    def __init__(self, plans, answer=None):
        self.plans = list(plans)
        self.answer = answer or {}
        self.prompts = []
        self.last_usage = None

    def generate_json(self, system, prompt, response_schema=None):
        self.prompts.append(prompt)
        if "Write ONE read-only PostgreSQL" in system:
            return self.plans.pop(0)
        return self.answer


@pytest.fixture
def ai_isolation(engines):
    """AI tests write to ops.ai_usage / ops.ai_response_cache; remove those rows so the real budget is untouched."""
    eng = engines[0]
    with eng.connect() as conn:
        start_id = conn.execute(text("SELECT coalesce(max(id), 0) FROM ops.ai_usage")).scalar()
        started = conn.execute(text("SELECT now()")).scalar()
    yield
    with eng.begin() as conn:
        conn.execute(text("DELETE FROM ops.ai_usage WHERE id > :i"), {"i": start_id})
        conn.execute(text("DELETE FROM ops.ai_response_cache WHERE created_at >= :t"), {"t": started})


def _fresh(settings, **kw):
    return settings.model_copy(update={"ai_cache_ttl_hours": 0, "ai_daily_request_budget": 10_000,
                                       "ai_max_requests_per_minute": 10_000, **kw})


def test_analyst_repairs_after_guard_rejection_with_one_repair(engines, ai_isolation):
    eng, ro, settings = engines
    with eng.connect() as conn:
        total = float(conn.execute(text("SELECT ROUND(SUM(net_sales), 2) FROM analytics.fact_sales WHERE is_revenue_order")).scalar())
    provider = FakeProvider(
        plans=[{"answerable": True, "reason": "", "approach": "x", "sql": "DROP TABLE analytics.fact_sales"},
               {"answerable": True, "reason": "", "approach": "sum",
                "sql": "SELECT ROUND(SUM(net_sales), 2) AS total FROM analytics.fact_sales WHERE is_revenue_order"}])
    out = analyst.ask(eng, ro, _fresh(settings), provider, "What were total net sales?")
    assert out["status"] == "success"
    assert out["repair_attempts"][0]["error"].startswith("not_select")
    assert "rejected" in provider.prompts[1]  # the error was fed back
    assert out["provider_requests"] == 2 and len(provider.prompts) == 2  # no separate answer request
    assert out["explanation_mode"] == "deterministic"
    assert out["grounding"]["grounded"] is True
    assert out["evidence"]["result"]["rows"][0][0] == pytest.approx(total)
    assert f"{total:,.2f}" in out["answer"]


def test_normal_question_uses_exactly_one_request(engines, ai_isolation):
    eng, ro, settings = engines
    provider = FakeProvider([{"answerable": True, "reason": "", "approach": "count",
                              "sql": "SELECT region, COUNT(*) AS countries FROM analytics.dim_geography GROUP BY 1 ORDER BY 2 DESC"}])
    out = analyst.ask(eng, ro, _fresh(settings), provider, "How many countries per region?")
    assert out["status"] == "success" and out["provider_requests"] == 1 and len(provider.prompts) == 1
    assert out["grounding"]["grounded"] is True
    assert "Order history in the warehouse runs from" in provider.prompts[0]


def test_explain_is_optional_and_flags_invented_numbers(engines, ai_isolation):
    eng, ro, settings = engines
    st = _fresh(settings, ai_cache_ttl_hours=1)
    provider = FakeProvider(
        plans=[{"answerable": True, "reason": "", "approach": "count", "sql": "SELECT COUNT(*) AS n FROM analytics.dim_geography"}],
        answer={"answer": "There are 9,999 countries and revenue grew 87%.", "key_findings": [], "hypotheses": [],
                "caveats": [], "suggested_followups": []})
    out = analyst.ask(eng, ro, st, provider, "How many countries are there (explain test)?")
    assert len(provider.prompts) == 1
    exp = analyst.explain(eng, st, provider, out["response_id"])
    assert len(provider.prompts) == 2 and exp["provider_requests"] == 1
    assert exp["grounding"]["grounded"] is False and "9,999" in exp["grounding"]["ungrounded_numbers"]
    again = analyst.explain(eng, st, provider, out["response_id"])  # stored: no new request
    assert again["cached"] is True and len(provider.prompts) == 2
    with pytest.raises(LookupError):
        analyst.explain(eng, st, provider, "0" * 64)


def test_analyst_unanswerable_and_persistent_failure(engines, ai_isolation):
    eng, ro, settings = engines
    st = _fresh(settings)
    p1 = FakeProvider([{"answerable": False, "reason": "No weather data", "approach": "", "sql": ""}])
    assert analyst.ask(eng, ro, st, p1, "Will it rain?")["status"] == "unanswerable"
    bad = {"answerable": True, "reason": "", "approach": "", "sql": "SELECT * FROM raw.orders"}
    p2 = FakeProvider([bad, bad, bad])
    out = analyst.ask(eng, ro, st, p2, "Show raw orders")
    assert out["status"] == "failed" and len(out["attempts"]) == 2 and len(p2.prompts) == 2  # 1 + one repair
    p3 = FakeProvider([bad, bad])
    out = analyst.ask(eng, ro, _fresh(settings, ai_max_repair_attempts=0), p3, "Show raw orders again")
    assert len(p3.prompts) == 1
