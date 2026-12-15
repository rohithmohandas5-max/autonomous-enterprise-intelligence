import pytest

pytestmark = pytest.mark.integration

# ``client`` (signed in as an administrator) comes from conftest.py.


@pytest.mark.parametrize("path", [
    "/api/v1/health", "/api/v1/meta/filters", "/api/v1/dataset", "/api/v1/kpis", "/api/v1/kpis/definitions",
    "/api/v1/analytics/timeseries?grain=week", "/api/v1/analytics/breakdown?dimension=category",
    "/api/v1/analytics/customers", "/api/v1/analytics/cohorts", "/api/v1/analytics/products",
    "/api/v1/analytics/marketing", "/api/v1/analytics/operations", "/api/v1/data-quality", "/api/v1/sql/queries",
    "/api/v1/forecasts", "/api/v1/churn", "/api/v1/anomalies", "/api/v1/ai/status", "/api/v1/reports/types",
    "/api/v1/export/kpis.csv", "/api/v1/pipeline/runs",
])
def test_get_endpoints(client, path):
    r = client.get(path)
    assert r.status_code == 200, r.text


def test_health_reports_ready(client):
    body = client.get("/api/v1/health").json()
    assert body["database"] == "up" and body["warehouse_ready"] is True


def test_dataset_is_labelled_synthetic(client):
    assert client.get("/api/v1/dataset").json()["classification"] == "SYNTHETIC"


def test_kpi_registry_has_at_least_20_documented_kpis(client):
    defs = client.get("/api/v1/kpis/definitions").json()
    assert len(defs) >= 20
    for d in defs:
        assert d["formula"] and d["meaning"] and d["limitations"]


def test_validation_errors(client):
    assert client.get("/api/v1/kpis?start_date=2025-02-01&end_date=2025-01-01").status_code == 422
    assert client.get("/api/v1/kpis?ids=not_a_kpi").status_code == 422
    assert client.get("/api/v1/analytics/breakdown?dimension=password").status_code == 422
    assert client.post("/api/v1/scenarios/pricing", json={"price_change_pct": 5}).status_code == 422


def test_sql_library_query_runs(client):
    queries = client.get("/api/v1/sql/queries").json()
    assert len(queries) >= 40
    r = client.post(f"/api/v1/sql/queries/{queries[0]['id']}/run?max_rows=5")
    assert r.status_code == 200 and r.json()["row_count"] <= 5


def test_ai_ask_without_key_explains_configuration(client, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "gemini_api_key", None)
    r = client.post("/api/v1/ai/ask", json={"question": "What was revenue?"})
    assert r.status_code == 503
    assert "GEMINI_API_KEY" in r.json()["detail"]["message"]


def test_rca_and_scenarios(client):
    r = client.post("/api/v1/rca", json={"comparison": "year_ago"})
    assert r.status_code == 200 and r.json()["summary"]
    for path, body in [("pricing", {"price_change_pct": 0.05}), ("marketing", {"spend_change_pct": 0.1}),
                       ("demand", {"growth_pct": 0.1}), ("retention", {"churn_reduction_pct": 0.1})]:
        res = client.post(f"/api/v1/scenarios/{path}", json=body)
        assert res.status_code == 200, res.text
        assert res.json()["label"].startswith("HYPOTHETICAL")


def test_report_generation_and_download(client):
    r = client.post("/api/v1/reports", json={"report_type": "data_quality", "file_format": "pdf"})
    assert r.status_code == 200, r.text
    dl = client.get(f"/api/v1/reports/{r.json()['report_id']}/download")
    assert dl.status_code == 200 and dl.content[:4] == b"%PDF"
    assert "attachment" in dl.headers["content-disposition"]


def test_report_download_survives_an_ephemeral_filesystem(client):
    """Hosted instances lose local files on restart: the download must come from the database."""
    from app.core.config import get_settings

    r = client.post("/api/v1/reports", json={"report_type": "data_quality", "file_format": "csv"})
    assert r.status_code == 200, r.text
    (get_settings().reports_dir / r.json()["file_name"]).unlink()  # simulate a restart wiping the disk
    dl = client.get(f"/api/v1/reports/{r.json()['report_id']}/download")
    assert dl.status_code == 200 and len(dl.content) == r.json()["size_bytes"]
    listed = {x["report_id"]: x for x in client.get("/api/v1/reports").json()}
    assert listed[r.json()["report_id"]]["size_bytes"] == r.json()["size_bytes"]


def test_older_reports_without_stored_content_are_served_from_disk(client):
    from sqlalchemy import text

    from app.database.session import get_engine

    r = client.post("/api/v1/reports", json={"report_type": "data_quality", "file_format": "csv"}).json()
    with get_engine().begin() as conn:  # a row written before migration 0005: file only
        conn.execute(text("UPDATE ops.report_runs SET content = NULL WHERE report_id = :i"), {"i": r["report_id"]})
    dl = client.get(f"/api/v1/reports/{r['report_id']}/download")
    assert dl.status_code == 200 and len(dl.content) == r["size_bytes"]


def test_pipeline_trigger_requires_admin(role_client, monkeypatch):
    """v1.1: an administrator session or the service X-API-Key; no development bypass any more."""
    from fastapi.testclient import TestClient
    from pydantic import SecretStr

    from app.core.config import get_settings
    from app.main import app

    monkeypatch.setattr(get_settings(), "admin_api_key", SecretStr("secret-test-key"))
    anon = TestClient(app)
    body = {"steps": ["kpi_snapshot"]}
    assert anon.post("/api/v1/pipeline/runs", json=body).status_code == 401
    assert anon.post("/api/v1/pipeline/runs", json=body, headers={"X-API-Key": "wrong"}).status_code == 401
    assert role_client("analyst").post("/api/v1/pipeline/runs", json=body).status_code == 403


def test_statement_timeout_is_reported_as_timeout_not_outage():
    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError

    from app.database.session import get_readonly_engine
    from app.main import db_unavailable

    try:
        with get_readonly_engine().connect() as conn:
            conn.execute(text("SET LOCAL statement_timeout = 50"))
            conn.execute(text("SELECT pg_sleep(0.5)"))
    except OperationalError as exc:
        import asyncio

        resp = asyncio.run(db_unavailable(None, exc))
        assert resp.status_code == 504 and b"time limit" in resp.body
    else:
        raise AssertionError("expected a statement timeout")


def test_report_capacity_and_database_only(client, monkeypatch):
    from app.core.config import get_settings
    from app.reporting import service
    settings = get_settings()
    monkeypatch.setattr(settings, "reports_write_files", False)
    url = "/api/v1/reports"
    body = {"report_type": "data_quality", "file_format": "csv"}
    with service._report_slot:
        assert client.post(url, json=body).status_code == 429
    result = client.post(url, json=body)
    assert result.status_code == 200
    report = result.json()
    assert not (settings.reports_dir / report["file_name"]).exists()
    assert len(client.get(url + "/" + report["report_id"] + "/download").content) == report["size_bytes"]
    monkeypatch.setattr(settings, "report_storage_bytes", 1)
    assert client.post(url, json=body).status_code == 429
