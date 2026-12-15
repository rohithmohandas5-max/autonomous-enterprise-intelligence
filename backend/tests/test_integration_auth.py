"""Authentication, sessions, CSRF, roles, account tokens, lockout, rate limits and audit events."""

import secrets
from urllib.parse import parse_qs

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

pytestmark = pytest.mark.integration


@pytest.fixture
def anon():
    """A fresh client without a session (function scope: logins in a test must not leak into the next)."""
    from app.main import app

    return TestClient(app)


@pytest.fixture
def engine():
    from app.database.session import get_engine

    return get_engine()


@pytest.fixture
def settings():
    from app.core.config import get_settings

    return get_settings()


@pytest.fixture
def temp_user(engine, settings, test_domain):
    """A fresh viewer account per test: (email, password, id)."""
    from app.auth import service as auth

    email = f"tmp-{secrets.token_hex(4)}@{test_domain}"
    password = secrets.token_urlsafe(16)
    uid = auth.create_user(engine, settings, email, "viewer", password=password)
    return email, password, uid


def _token_from(url: str) -> str:
    return parse_qs(url.split("#", 1)[1])["token"][0]


# ------------------------------------------------------------------ unauthenticated access
@pytest.mark.parametrize("method,path", [
    ("get", "/api/v1/kpis"), ("get", "/api/v1/dataset"), ("get", "/api/v1/forecasts"), ("get", "/api/v1/churn"),
    ("get", "/api/v1/export/kpis.csv"), ("get", "/api/v1/ai/usage"), ("post", "/api/v1/ai/sql"),
    ("post", "/api/v1/ai/ask"), ("post", "/api/v1/rca"), ("post", "/api/v1/pipeline/runs"),
    ("get", "/api/v1/admin/users"), ("get", "/api/v1/admin/audit"), ("get", "/api/v1/auth/me"),
])
def test_protected_routes_need_a_session(anon, method, path):
    r = getattr(anon, method)(path, **({"json": {}} if method == "post" else {}))
    assert r.status_code == 401, (path, r.text)
    assert r.json()["detail"]["code"] == "not_authenticated"


def test_health_is_public_but_minimal(anon, client):
    public = anon.get("/api/v1/health").json()
    assert set(public) == {"status", "reasons", "database", "warehouse_ready"}
    full = client.get("/api/v1/health").json()
    assert "last_pipeline_run" in full and "environment" in full
    assert anon.get("/api/v1/health/ready").status_code == 200


def test_forged_session_cookie_is_rejected(anon):
    from app.main import app

    c = TestClient(app, cookies={"aeip_session": secrets.token_urlsafe(32)})
    assert c.get("/api/v1/kpis").status_code == 401


# ------------------------------------------------------------------ login
def test_invalid_credentials_do_not_reveal_accounts(anon, test_users, test_domain):
    email, _ = test_users["viewer"]
    wrong = anon.post("/api/v1/auth/login", json={"email": email, "password": "not the password at all"})
    unknown = anon.post("/api/v1/auth/login", json={"email": f"nobody@{test_domain}", "password": "x" * 14})
    malformed = anon.post("/api/v1/auth/login", json={"email": "' OR 1=1 --", "password": "x"})
    for r in (wrong, unknown, malformed):
        assert r.status_code == 401
    assert wrong.json() == unknown.json() == malformed.json()


def test_session_cookie_flags(test_users):
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/login", json={"email": test_users["viewer"][0], "password": test_users["viewer"][1]})
    cookies = [v for k, v in r.headers.multi_items() if k.lower() == "set-cookie"]
    session = next(x for x in cookies if x.startswith("aeip_session="))
    assert "HttpOnly" in session and "samesite=strict" in session.lower() and "Path=/" in session
    csrf = next(x for x in cookies if x.startswith("aeip_csrf="))
    assert "HttpOnly" not in csrf
    assert r.json()["user"]["role"] == "viewer" and "password" not in r.text.lower().replace("password_change", "")


def test_lockout_after_repeated_failures(anon, engine, settings, temp_user):
    email, password, uid = temp_user
    for _ in range(settings.login_max_failures):
        assert anon.post("/api/v1/auth/login", json={"email": email, "password": "wrong-password-xyz"}).status_code == 401
    # Correct password while locked: still refused, with the same generic message.
    r = anon.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 401
    with engine.connect() as conn:
        assert conn.execute(text("SELECT locked_until > now() FROM ops.app_users WHERE id = :u"), {"u": uid}).scalar()
        reasons = [x for (x,) in conn.execute(text("""SELECT details->>'reason' FROM ops.audit_events
                                                     WHERE action = 'login' AND target = :e"""), {"e": email})]
    assert "account_locked_now" in reasons and "account_locked" in reasons
    with engine.begin() as conn:  # lock expires
        conn.execute(text("UPDATE ops.app_users SET locked_until = now() - interval '1 second' WHERE id = :u"), {"u": uid})
    assert anon.post("/api/v1/auth/login", json={"email": email, "password": password}).status_code == 200


def test_login_rate_limit(anon, settings, test_domain):
    codes = [anon.post("/api/v1/auth/login", json={"email": f"rl@{test_domain}", "password": "x" * 12}).status_code
             for _ in range(settings.login_rate_limit_per_minute + 2)]
    assert codes[-1] == 429 and set(codes[:settings.login_rate_limit_per_minute]) == {401}


def test_general_api_rate_limit(client, monkeypatch, settings):
    monkeypatch.setattr(settings, "rate_limit_per_minute", 5)
    codes = [client.get("/api/v1/kpis/definitions").status_code for _ in range(7)]
    assert codes[:5] == [200] * 5 and codes[-1] == 429


# ------------------------------------------------------------------ sessions
def test_logout_revokes_the_session(temp_user, login_as):
    c = login_as(*temp_user[:2])
    assert c.get("/api/v1/kpis/definitions").status_code == 200
    assert c.post("/api/v1/auth/logout").status_code == 200
    assert c.get("/api/v1/kpis/definitions").status_code == 401


def test_idle_and_absolute_expiry(engine, temp_user, login_as):
    c = login_as(*temp_user[:2])
    uid = temp_user[2]
    with engine.begin() as conn:
        conn.execute(text("UPDATE ops.auth_sessions SET last_seen_at = now() - interval '1 day' WHERE user_id = :u"),
                     {"u": uid})
    assert c.get("/api/v1/kpis/definitions").status_code == 401
    c2 = login_as(*temp_user[:2])
    with engine.begin() as conn:
        conn.execute(text("""UPDATE ops.auth_sessions SET expires_at = now() - interval '1 second'
                             WHERE user_id = :u AND revoked_at IS NULL"""), {"u": uid})
    assert c2.get("/api/v1/kpis/definitions").status_code == 401


def test_session_tokens_are_stored_hashed(engine, temp_user, login_as):
    c = login_as(*temp_user[:2])
    raw = c.cookies.get("aeip_session")
    with engine.connect() as conn:
        stored = [h for (h,) in conn.execute(text("SELECT token_hash FROM ops.auth_sessions WHERE user_id = :u"),
                                             {"u": temp_user[2]})]
    assert raw not in stored and len(stored[0]) == 64


# ------------------------------------------------------------------ CSRF
def test_csrf_required_for_state_changes(test_users, login_as):
    c = login_as(*test_users["analyst"])
    good = c.headers.pop("X-CSRF-Token")
    body = {"sql": "SELECT 1 AS x"}
    missing = c.post("/api/v1/ai/sql", json=body)
    assert missing.status_code == 403 and missing.json()["detail"]["code"] == "csrf_failed"
    assert c.post("/api/v1/ai/sql", json=body, headers={"X-CSRF-Token": "forged"}).status_code == 403
    assert c.post("/api/v1/ai/sql", json=body, headers={"X-CSRF-Token": good}).status_code == 200
    assert c.get("/api/v1/kpis/definitions").status_code == 200  # safe methods need no token


# ------------------------------------------------------------------ roles
def test_viewer_permissions(role_client):
    v = role_client("viewer")
    assert v.get("/api/v1/kpis").status_code == 200
    assert v.post("/api/v1/rca", json={"comparison": "year_ago"}).status_code == 200
    assert v.post("/api/v1/scenarios/demand", json={"growth_pct": 0.1}).status_code == 200
    for method, path, body in [("post", "/api/v1/ai/sql", {"sql": "SELECT 1"}), ("post", "/api/v1/ai/ask",
                               {"question": "x"}), ("get", "/api/v1/ai/usage", None), ("get", "/api/v1/ai/schema", None),
                               ("post", "/api/v1/reports", {"report_type": "executive"}),
                               ("get", "/api/v1/admin/users", None), ("post", "/api/v1/pipeline/runs", {})]:
        r = getattr(v, method)(path, **({"json": body} if body is not None else {}))
        assert r.status_code == 403, (path, r.text)
        assert r.json()["detail"]["code"] == "forbidden"


def test_analyst_permissions(role_client):
    a = role_client("analyst")
    assert a.post("/api/v1/ai/sql", json={"sql": "SELECT 1 AS x"}).status_code == 200
    assert a.get("/api/v1/ai/usage").status_code == 200
    assert a.get("/api/v1/admin/users").status_code == 403
    assert a.get("/api/v1/admin/audit").status_code == 403
    assert a.post("/api/v1/pipeline/runs", json={"steps": ["kpi_snapshot"]}).status_code == 403


def test_sql_guard_still_applies_to_authenticated_analysts(role_client):
    r = role_client("analyst").post("/api/v1/ai/sql", json={"sql": "DROP TABLE analytics.fact_sales"})
    assert r.status_code == 200 and r.json()["status"] == "rejected"


def test_api_key_is_a_service_credential(anon, monkeypatch, settings):
    from pydantic import SecretStr

    key = secrets.token_urlsafe(24)
    monkeypatch.setattr(settings, "admin_api_key", SecretStr(key))
    assert anon.get("/api/v1/pipeline/runs", headers={"X-API-Key": key}).status_code == 200
    assert anon.get("/api/v1/pipeline/runs", headers={"X-API-Key": key + "x"}).status_code == 401


# ------------------------------------------------------------------ provisioning, reset, roles, audit
def test_invitation_flow(client, anon, engine, login_as, test_domain):
    email = f"invitee-{secrets.token_hex(3)}@{test_domain}"
    r = client.post("/api/v1/admin/users", json={"email": email, "role": "analyst"})
    assert r.status_code == 201, r.text
    token = _token_from(r.json()["invite_url"])
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM ops.account_tokens WHERE token_hash = :t"),
                            {"t": token}).scalar() == 0  # only the hash is stored
    # No password yet: cannot sign in.
    assert anon.post("/api/v1/auth/login", json={"email": email, "password": "anything long enough"}).status_code == 401
    weak = anon.post("/api/v1/auth/account-token", json={"token": token, "new_password": "password123"})
    assert weak.status_code == 400 and weak.json()["detail"]["code"] == "password_policy"
    pw = "a long invitation passphrase " + secrets.token_hex(2)
    assert anon.post("/api/v1/auth/account-token", json={"token": token, "new_password": pw}).status_code == 200
    reuse = anon.post("/api/v1/auth/account-token", json={"token": token, "new_password": pw + "2"})
    assert reuse.status_code == 400 and reuse.json()["detail"]["code"] == "invalid_token"
    c = login_as(email, pw)
    assert c.get("/api/v1/auth/me").json()["user"]["role"] == "analyst"
    assert client.post("/api/v1/admin/users", json={"email": email, "role": "viewer"}).status_code == 400  # duplicate


def test_reset_link_and_role_change_end_sessions(client, anon, temp_user, login_as):
    email, password, uid = temp_user
    c = login_as(email, password)
    r = client.post(f"/api/v1/admin/users/{uid}/reset")
    assert r.status_code == 200
    assert c.get("/api/v1/kpis/definitions").status_code == 200  # old password still valid until used
    new = "brand new reset passphrase " + secrets.token_hex(2)
    assert anon.post("/api/v1/auth/account-token", json={"token": _token_from(r.json()["url"]),
                                                         "new_password": new}).status_code == 200
    assert c.get("/api/v1/kpis/definitions").status_code == 401  # sessions ended by the reset
    c = login_as(email, new)
    assert client.patch(f"/api/v1/admin/users/{uid}", json={"role": "analyst"}).status_code == 200
    assert c.get("/api/v1/kpis/definitions").status_code == 401  # role change ends sessions
    assert client.patch(f"/api/v1/admin/users/{uid}", json={"is_active": False}).status_code == 200
    assert anon.post("/api/v1/auth/login", json={"email": email, "password": new}).status_code == 401


def test_admin_cannot_remove_own_access(client):
    me = client.get("/api/v1/auth/me").json()["user"]
    r = client.patch(f"/api/v1/admin/users/{me['id']}", json={"role": "viewer"})
    assert r.status_code == 400


def test_password_change_and_expiry(engine, settings, monkeypatch, temp_user, login_as):
    email, password, uid = temp_user
    monkeypatch.setattr(settings, "password_max_age_days", 30)
    with engine.begin() as conn:
        conn.execute(text("UPDATE ops.app_users SET password_changed_at = now() - interval '31 days' WHERE id = :u"),
                     {"u": uid})
    c = login_as(email, password)
    assert c.get("/api/v1/auth/me").json()["user"]["password_change_required"] is True
    blocked = c.get("/api/v1/kpis/definitions")
    assert blocked.status_code == 403 and blocked.json()["detail"]["code"] == "password_change_required"
    assert c.post("/api/v1/auth/password", json={"current_password": "wrong", "new_password": "x" * 20}).status_code == 400
    assert c.post("/api/v1/auth/password", json={"current_password": password,
                                                 "new_password": password}).status_code == 400  # must differ
    new = "an entirely new passphrase " + secrets.token_hex(2)
    assert c.post("/api/v1/auth/password", json={"current_password": password, "new_password": new}).status_code == 200
    assert c.get("/api/v1/kpis/definitions").status_code == 200  # current session kept
    login_as(email, new)


def test_audit_log(client, test_users):
    rows = client.get("/api/v1/admin/audit?limit=200").json()
    actions = {r["action"] for r in rows}
    assert {"login", "user_create"} <= actions
    assert not any("password" in str(r.get("details") or "").lower() for r in rows)


def test_security_headers_on_api_responses(client):
    r = client.get("/api/v1/kpis/definitions")
    assert r.headers["cache-control"] == "no-store"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"


def test_untrusted_request_id_is_replaced(client):
    r = client.get("/api/v1/kpis/definitions", headers={"X-Request-ID": "bad id <script>"})
    assert r.headers["x-request-id"] != "bad id <script>" and "\n" not in r.headers["x-request-id"]


def test_token_issuance_and_consumption_are_serialized(engine, settings, temp_user):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.auth import service

    uid = temp_user[2]
    barrier = Barrier(2)

    def issue(_):
        barrier.wait(timeout=5)
        return service.issue_account_token(engine, settings, uid, "reset")

    with ThreadPoolExecutor(2) as pool:
        tokens = list(pool.map(issue, range(2)))
    with engine.connect() as conn:
        live = conn.execute(text("SELECT token_hash FROM ops.account_tokens WHERE user_id=:u AND used_at IS NULL"),
                            {"u": uid}).scalar_one()
    token = next(t for t in tokens if service.token_hash(t) == live)

    def consume(_):
        barrier.wait(timeout=5)
        try:
            service.consume_account_token(engine, settings, token, secrets.token_urlsafe(20))
            return True
        except service.AccountError:
            return False

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(consume, range(2))) == [False, True]


def test_quarantine_and_service_scope(anon, settings, role_client, monkeypatch):
    from pydantic import SecretStr
    key = secrets.token_urlsafe(24)
    monkeypatch.setattr(settings, "admin_api_key", SecretStr(key))
    for path in ("admin/users", "kpis", "data-quality/quarantine/orders"):
        assert anon.get("/api/v1/" + path, headers={"X-API-Key": key}).status_code == 403
    assert anon.post("/api/v1/pipeline/runs", json={}, headers={"X-API-Key": key}).status_code == 403
    for role in ("viewer", "analyst", "admin"):
        response = role_client(role).get("/api/v1/data-quality/quarantine/orders")
        assert response.status_code == (200 if role == "admin" else 403)


def test_password_change_retires_pending_reset(engine, settings, temp_user):
    from app.auth import service
    email, password, uid = temp_user
    token = service.issue_account_token(engine, settings, uid, "reset")
    _, _, user = service.authenticate(engine, settings, email, password, None, None)
    service.change_password(engine, settings, user, password, secrets.token_urlsafe(24))
    with pytest.raises(service.AccountError):
        service.consume_account_token(engine, settings, token, secrets.token_urlsafe(24))


def test_failed_session_insert_rolls_back_login(engine, settings, temp_user):
    from sqlalchemy import event

    from app.auth import service
    email, password, uid = temp_user

    def interrupt(conn, cursor, statement, parameters, context, executemany):
        if "INSERT INTO ops.auth_sessions" in statement:
            raise RuntimeError("simulated write failure")
    event.listen(engine, "before_cursor_execute", interrupt)
    try:
        with pytest.raises(RuntimeError, match="simulated"):
            service.authenticate(engine, settings, email, password, None, None)
    finally:
        event.remove(engine, "before_cursor_execute", interrupt)
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT last_login_at FROM ops.app_users WHERE id=:u"), {"u": uid}) is None
