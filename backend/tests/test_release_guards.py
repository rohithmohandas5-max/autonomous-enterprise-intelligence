import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.ai import usage
from app.ai.provider import ProviderUnavailableError
from app.api.deps import engine_dep
from app.core.config import Settings
from app.main import app
from scripts.hosted.publish_database import check_target


def test_flight_deadline_does_not_start_duplicate():
    entered, release = threading.Event(), threading.Event()
    now = time.perf_counter()

    def slow():
        entered.set()
        assert release.wait(3)
        return {"status": "ok"}

    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(usage.single_flight, "exclusive", usage.RequestBudget(now, now + 4), slow)
        assert entered.wait(2)
        try:
            with pytest.raises(ProviderUnavailableError, match="deadline"):
                usage.single_flight("exclusive", usage.RequestBudget(now, now), lambda: pytest.fail("duplicate"))
        finally:
            release.set()
        assert first.result() == {"status": "ok"}
    assert "exclusive" not in usage._flights


def test_liveness_independent_of_database(monkeypatch):
    class Offline:
        def connect(self):
            raise ConnectionError("private details")

    monkeypatch.setitem(app.dependency_overrides, engine_dep, Offline)
    client = TestClient(app)
    assert client.get("/api/v1/live").status_code == 200
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 503 and response.json() == {"ready": False}


def test_production_fails_closed():
    settings = Settings(app_env="production", postgres_password=None, app_db_user="", readonly_db_password="x")
    with pytest.raises(ValueError, match="distinct"):
        settings.validate_web_runtime()
    valid = settings.model_copy(update={"app_db_user": "web", "app_db_password": settings.readonly_db_password,
                                        "public_base_url": "https://demo.example.org"})
    valid.validate_web_runtime()
    with pytest.raises(ValueError, match="HTTPS"):
        valid.model_copy(update={"public_base_url": "http://localhost:5173"}).validate_web_runtime()


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1", "db.internal", "ep-test-pooler.neon.tech"])
def test_destination_guard(host):
    with pytest.raises(SystemExit):
        check_target({"dbname": "aeip"}, {"host": host, "dbname": "aeip", "user": "owner",
                                         "sslmode": "verify-full"}, f"{host}/aeip", True)


def test_source_revision_must_match():
    from scripts.hosted.publish_database import check_source

    class OldSource:
        def execute(self, statement):
            return self

        def fetchall(self):
            return [("0004",)]

    with pytest.raises(SystemExit, match="0005"):
        check_source(OldSource())


def test_credentials_redacted_in_structured_logs():
    import logging

    from app.core.logging import JsonFormatter, RedactingFilter
    record = logging.makeLogRecord({"msg": "ALTER ROLE runtime PASSWORD 'private-value'",
                                    "ai": {"access_token": "nested-private"}, "user": "private@example.org"})
    RedactingFilter().filter(record)
    formatted = JsonFormatter().format(record)
    assert "private" not in formatted
