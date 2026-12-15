"""Unit tests: password policy and hashing, role ranks, log redaction, rate limiting, security headers."""

import logging

import pytest

from app.auth.passwords import (
    PasswordPolicyError,
    check_policy,
    hash_password,
    needs_rehash,
    verify_password,
)
from app.auth.service import AccountError, CurrentUser, normalise_email, token_hash
from app.core.logging import RedactingFilter, redact
from app.core.security import RateLimiter, security_headers


@pytest.mark.parametrize("pw", ["short", "password1234".replace("1234", ""), "aaaaaaaaaaaaaa", "password123",
                                "x" * 129])
def test_policy_rejects_weak_passwords(pw):
    with pytest.raises(PasswordPolicyError):
        check_policy(pw, 12)


def test_policy_rejects_email_name_and_accepts_passphrase():
    with pytest.raises(PasswordPolicyError):
        check_policy("maria.lopez-2026!", 12, "maria.lopez@example.com")
    check_policy("correct horse battery staple", 12, "maria@example.com")


def test_argon2id_hash_and_verify():
    h = hash_password("correct horse battery staple")
    assert h.startswith("$argon2id$") and "correct" not in h
    assert verify_password(h, "correct horse battery staple")
    assert not verify_password(h, "correct horse battery stapl")
    assert not verify_password(None, "anything at all")  # unknown user: same work, always false
    assert not verify_password("not-a-hash", "x")
    assert not needs_rehash(h) and needs_rehash("garbage")


def test_hashes_are_salted():
    assert hash_password("same passphrase here") != hash_password("same passphrase here")


def test_email_normalisation():
    assert normalise_email("  Alice@Example.COM ") == "alice@example.com"
    for bad in ["", "no-at-sign", "a@b", "a b@example.com", "x" * 250 + "@example.com"]:
        with pytest.raises(AccountError):
            normalise_email(bad)


def test_role_hierarchy():
    viewer = CurrentUser(1, "v@x.io", None, "viewer", False)
    admin = CurrentUser(2, "a@x.io", None, "admin", False)
    assert viewer.has_role("viewer") and not viewer.has_role("analyst") and not viewer.has_role("admin")
    assert admin.has_role("viewer") and admin.has_role("analyst") and admin.has_role("admin")
    assert "session_hash" not in viewer.public() and "csrf_hash" not in viewer.public()


def test_token_hash_is_sha256_hex():
    assert len(token_hash("abc")) == 64 and token_hash("abc") != token_hash("abd")


@pytest.mark.parametrize("raw,secret", [
    ("calling with key AIzaSyA1234567890abcdefghijklmnopqrstu", "AIzaSyA1234567890abcdefghijklmnopqrstu"),
    ("postgresql+psycopg://aeip:SuperSecret99@db:5432/aeip", "SuperSecret99"),
    ("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig", "eyJhbGciOiJIUzI1NiJ9.payload.sig"),
    ("password=hunter2hunter2 next", "hunter2hunter2"),
    ('{"x-goog-api-key": "k-1234567890"}', "k-1234567890"),
    ("cookie aeip_session=abcdefghijklmnop", "abcdefghijklmnop"),
])
def test_redaction(raw, secret):
    assert secret not in redact(raw)


def test_redacting_filter_cleans_args_and_exceptions():
    record = logging.LogRecord("t", logging.ERROR, __file__, 1, "url %s", ("postgresql://u:pw12345@h/db",), None)
    RedactingFilter().filter(record)
    assert "pw12345" not in record.getMessage()
    try:
        raise RuntimeError("password=topsecret123")
    except RuntimeError:
        import sys
        rec = logging.LogRecord("t", logging.ERROR, __file__, 1, "boom", None, sys.exc_info())
    RedactingFilter().filter(rec)
    assert "topsecret123" not in rec.exc_text


def test_rate_limiter_window():
    rl = RateLimiter()
    assert all(rl.hit("b", "ip", 3, 60) is None for _ in range(3))
    wait = rl.hit("b", "ip", 3, 60)
    assert wait is not None and 0 < wait <= 60
    assert rl.hit("b", "other-ip", 3, 60) is None  # per key
    assert rl.hit("b", "ip", 0, 60) is None  # 0 disables
    rl.reset()
    assert rl.hit("b", "ip", 3, 60) is None


def test_security_headers():
    api = security_headers("/api/v1/kpis", production=True)
    assert api["Cache-Control"] == "no-store" and "default-src 'none'" in api["Content-Security-Policy"]
    assert api["X-Frame-Options"] == "DENY" and "max-age=" in api["Strict-Transport-Security"]
    spa = security_headers("/", production=False)
    assert "script-src 'self'" in spa["Content-Security-Policy"] and "Strict-Transport-Security" not in spa
    assert "unsafe-eval" not in spa["Content-Security-Policy"]


def test_database_urls_support_cloud_sql_unix_sockets():
    from pydantic import SecretStr

    from app.core.config import Settings

    s = Settings(postgres_password=SecretStr("o"), readonly_db_password=SecretStr("r"), app_db_user="aeip_app",
                 app_db_password=SecretStr("a"), postgres_host="/cloudsql/proj:asia-south1:aeip-pg")
    url = s.app_database_url
    assert url.username == "aeip_app" and url.host is None
    assert url.query["host"] == "/cloudsql/proj:asia-south1:aeip-pg"
    tcp = Settings(postgres_password=SecretStr("o"), readonly_db_password=SecretStr("r"), postgres_host="db", app_db_user="",
                   postgres_sslmode="require")
    assert tcp.database_url.host == "db" and tcp.database_url.query["sslmode"] == "require"
    assert tcp.app_database_url.username == tcp.postgres_user  # no runtime role -> owner


def test_client_ip_ignores_spoofed_forwarded_for(monkeypatch):
    from types import SimpleNamespace

    from app.auth import deps

    def req(xff=None):
        headers = {"x-forwarded-for": xff} if xff else {}
        return SimpleNamespace(headers=headers, client=SimpleNamespace(host="169.254.1.1"))

    monkeypatch.setattr(deps, "get_settings", lambda: SimpleNamespace(trusted_proxy_hops=0))
    assert deps.client_ip(req("6.6.6.6")) == "169.254.1.1"  # no trusted proxy: header ignored
    monkeypatch.setattr(deps, "get_settings", lambda: SimpleNamespace(trusted_proxy_hops=1))
    assert deps.client_ip(req("6.6.6.6, 203.0.113.9")) == "203.0.113.9"  # client-forged prefix ignored
    assert deps.client_ip(req("203.0.113.9")) == "203.0.113.9"
    assert deps.client_ip(req()) == "169.254.1.1"  # header missing: socket peer


def test_argon2_concurrency_is_bounded(monkeypatch):
    """At most MAX_CONCURRENT_HASHES Argon2 operations (64 MiB each) run at once."""
    import threading
    import time

    from app.auth import passwords

    active, peak, lock = 0, 0, threading.Lock()
    real = passwords._hasher

    class Probe:
        def hash(self, pw):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.05)
            with lock:
                active -= 1
            return "h"

    monkeypatch.setattr(passwords, "_hasher", Probe())
    threads = [threading.Thread(target=passwords.hash_password, args=("x",)) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert 1 <= peak <= passwords.MAX_CONCURRENT_HASHES
    monkeypatch.setattr(passwords, "_hasher", real)


def test_database_url_carries_tls_verification_settings():
    from pydantic import SecretStr

    from app.core.config import Settings

    s = Settings(postgres_password=SecretStr("o"), readonly_db_password=SecretStr("r"), app_db_user="",
                 postgres_host="ep-x.ap-southeast-1.aws.neon.tech", postgres_sslmode="verify-full",
                 postgres_sslrootcert="system")
    for url in (s.database_url, s.readonly_database_url, s.app_database_url):
        assert url.query["sslmode"] == "verify-full" and url.query["sslrootcert"] == "system"
