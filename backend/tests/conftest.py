import pytest
from sqlalchemy import text


def _warehouse_available() -> bool:
    try:
        from app.database.session import get_engine

        with get_engine().connect() as conn:
            return bool(conn.execute(text("SELECT to_regclass('analytics.fact_sales') IS NOT NULL")).scalar())
    except Exception:  # noqa: BLE001 - any failure means "not available"
        return False


def pytest_collection_modifyitems(config, items):
    if any("integration" in item.keywords for item in items) and not _warehouse_available():
        skip = pytest.mark.skip(reason="PostgreSQL warehouse not available (run the pipeline first)")
        for item in items:
            if "integration" in item.keywords:
                item.add_marker(skip)


# ---------------------------------------------------------------- authenticated API clients
TEST_EMAIL_DOMAIN = "aeip-tests.invalid"


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """Each test starts with empty in-memory rate-limit windows (tests share one client IP)."""
    try:
        from app.core.security import limiter
    except Exception:  # noqa: BLE001
        yield
        return
    limiter.reset()
    yield


@pytest.fixture(scope="session")
def test_users():
    """One account per role with a random password; removed (with sessions, tokens, audit rows) afterwards."""
    import secrets

    from app.auth import service as auth
    from app.core.config import get_settings
    from app.database.session import get_engine

    engine, settings = get_engine(), get_settings()
    run = secrets.token_hex(4)
    users = {}
    for role in ("admin", "analyst", "viewer"):
        email = f"{role}-{run}@{TEST_EMAIL_DOMAIN}"
        password = secrets.token_urlsafe(18)
        auth.create_user(engine, settings, email, role, f"Test {role}", password=password)
        users[role] = (email, password)
    yield users
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM ops.audit_events WHERE actor_email LIKE :d OR target LIKE :d"),
                     {"d": f"%@{TEST_EMAIL_DOMAIN}"})
        conn.execute(text("DELETE FROM ops.app_users WHERE email LIKE :d"), {"d": f"%@{TEST_EMAIL_DOMAIN}"})


def login_client(email: str, password: str):
    """A TestClient signed in as the given user, sending the CSRF header on every request."""
    from fastapi.testclient import TestClient

    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return c


@pytest.fixture(scope="session")
def role_client(test_users):
    """role_client('viewer') -> a client signed in with that role (cached per session)."""
    cache = {}

    def get(role: str):
        if role not in cache:
            cache[role] = login_client(*test_users[role])
        return cache[role]

    return get


@pytest.fixture(scope="session")
def client(role_client):
    """Administrator client: the v1.0 API tests exercise every route."""
    return role_client("admin")


@pytest.fixture(scope="session")
def login_as():
    return login_client


@pytest.fixture(scope="session")
def test_domain():
    return TEST_EMAIL_DOMAIN
