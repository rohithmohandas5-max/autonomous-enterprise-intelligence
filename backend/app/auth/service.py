"""Accounts, sessions, one-time tokens and the audit log.

* Sessions are opaque random tokens (256 bits) in an HttpOnly cookie. The database stores only their
  SHA-256 hash, so a database read does not yield usable sessions.
* Each session has a CSRF token (synchroniser token, also stored as a hash) that the browser sends
  back in the ``X-CSRF-Token`` header on state-changing requests.
* Sessions end after ``SESSION_IDLE_MINUTES`` without activity or ``SESSION_ABSOLUTE_HOURS`` after
  login, whichever is first, and on logout, password change, role change or deactivation.
* After ``LOGIN_MAX_FAILURES`` consecutive failures an account is locked for
  ``LOGIN_LOCKOUT_MINUTES``. Error messages never reveal whether an e-mail address exists.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.auth.passwords import check_policy, hash_password, needs_rehash, verify_password
from app.core.config import Settings

log = logging.getLogger("aeip.auth")

ROLES = ("viewer", "analyst", "admin")
ROLE_RANK = {r: i for i, r in enumerate(ROLES)}
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,189}\.[^@\s]{2,}$")
_LAST_SEEN_WRITE_INTERVAL = timedelta(seconds=60)


class AuthError(Exception):
    """Authentication failed. ``message`` is generic and safe to show."""

    def __init__(self, message: str = "Invalid e-mail address or password.", code: str = "invalid_credentials"):
        super().__init__(message)
        self.message = message
        self.code = code


class AccountError(ValueError):
    """An account operation was refused; the message is safe to show."""


@dataclass(frozen=True)
class CurrentUser:
    id: int
    email: str
    display_name: str | None
    role: str
    password_change_required: bool
    session_hash: str | None = None
    csrf_hash: str | None = None
    via_api_key: bool = False

    def has_role(self, role: str) -> bool:
        return ROLE_RANK[self.role] >= ROLE_RANK[role]

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "email": self.email, "display_name": self.display_name, "role": self.role,
                "password_change_required": self.password_change_required}


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalise_email(email: str) -> str:
    e = (email or "").strip().lower()
    if not _EMAIL.match(e) or len(e) > 254:
        raise AccountError("Enter a valid e-mail address.")
    return e


def _now() -> datetime:
    return datetime.now(UTC)


def _expired_password(settings: Settings, changed_at: datetime | None) -> bool:
    if settings.password_max_age_days <= 0:
        return False
    return changed_at is None or changed_at < _now() - timedelta(days=settings.password_max_age_days)


# ------------------------------------------------------------------------------ audit
def audit(engine: Engine, action: str, outcome: str = "success", actor: CurrentUser | None = None,
          target: str | None = None, ip: str | None = None, details: dict | None = None,
          actor_email: str | None = None) -> None:
    """Append to ops.audit_events and the application log. Never raises: auditing must not mask the action."""
    email = actor.email if actor else actor_email
    log.info("audit action=%s outcome=%s actor=%s target=%s ip=%s", action, outcome, email, target, ip)
    try:
        with engine.begin() as conn:
            conn.execute(text("""INSERT INTO ops.audit_events (actor_user_id, actor_email, action, outcome, target, ip,
                                                              details)
                                 VALUES (:uid, :email, :a, :o, :t, :ip, CAST(:d AS jsonb))"""),
                         {"uid": actor.id if actor else None, "email": email, "a": action, "o": outcome,
                          "t": target, "ip": ip, "d": json.dumps(details) if details else None})
    except Exception:  # noqa: BLE001
        log.exception("Could not write the audit event %s", action)


# ------------------------------------------------------------------------------ accounts
def create_user(engine: Engine, settings: Settings, email: str, role: str, display_name: str | None = None,
                password: str | None = None, created_by: int | None = None) -> int:
    email = normalise_email(email)
    if role not in ROLES:
        raise AccountError(f"Role must be one of {', '.join(ROLES)}.")
    pw_hash = None
    if password is not None:
        check_policy(password, settings.password_min_length, email)
        pw_hash = hash_password(password)
    with engine.begin() as conn:
        if conn.execute(text("SELECT 1 FROM ops.app_users WHERE email = :e"), {"e": email}).scalar():
            raise AccountError("An account with this e-mail address already exists.")
        return conn.execute(text("""
            INSERT INTO ops.app_users (email, display_name, role, password_hash, password_changed_at, created_by)
            VALUES (:e, :n, :r, CAST(:h AS text), CASE WHEN CAST(:h AS text) IS NULL THEN NULL ELSE now() END, :c)
            RETURNING id"""),
            {"e": email, "n": (display_name or "").strip()[:120] or None, "r": role, "h": pw_hash,
             "c": created_by}).scalar_one()


def issue_account_token(engine: Engine, settings: Settings, user_id: int, purpose: str,
                        created_by: int | None = None) -> str:
    """Create a one-time invitation / reset token. Earlier unused tokens of the user are invalidated."""
    token = secrets.token_urlsafe(32)
    with engine.begin() as conn:
        conn.execute(text("SELECT id FROM ops.app_users WHERE id=:u FOR UPDATE"), {"u": user_id})
        conn.execute(text("UPDATE ops.account_tokens SET used_at = now() WHERE user_id = :u AND used_at IS NULL"),
                     {"u": user_id})
        conn.execute(text("""INSERT INTO ops.account_tokens (token_hash, user_id, purpose, expires_at, created_by)
                             VALUES (:h, :u, :p, now() + make_interval(mins => :ttl), :c)"""),
                     {"h": token_hash(token), "u": user_id, "p": purpose, "ttl": settings.account_token_ttl_minutes,
                      "c": created_by})
    return token


def consume_account_token(engine: Engine, settings: Settings, token: str, new_password: str) -> dict:
    """Set a password from a one-time token. Unlocks the account and ends all its sessions."""
    with engine.begin() as conn:
        # Lock the account first, consistently with issuance and password changes.
        conn.execute(text("""SELECT id FROM ops.app_users WHERE id =
            (SELECT user_id FROM ops.account_tokens WHERE token_hash=:h) FOR UPDATE"""),
            {"h": token_hash(token or "")})
        row = conn.execute(text("""
            SELECT t.user_id, t.purpose, u.email, u.is_active FROM ops.account_tokens t
            JOIN ops.app_users u ON u.id = t.user_id
            WHERE t.token_hash = :h AND t.used_at IS NULL AND t.expires_at > now() FOR UPDATE OF t"""),
            {"h": token_hash(token or "")}).mappings().first()
        if not row or not row["is_active"]:
            raise AccountError("This link is invalid, already used or expired. Ask an administrator for a new one.")
        check_policy(new_password, settings.password_min_length, row["email"])
        conn.execute(text("UPDATE ops.account_tokens SET used_at = now() WHERE token_hash = :h"),
                     {"h": token_hash(token)})
        conn.execute(text("""UPDATE ops.app_users SET password_hash = :p, password_changed_at = now(),
                                 failed_attempts = 0, locked_until = NULL WHERE id = :u"""),
                     {"p": hash_password(new_password), "u": row["user_id"]})
        conn.execute(text("UPDATE ops.auth_sessions SET revoked_at = now() WHERE user_id = :u AND revoked_at IS NULL"),
                     {"u": row["user_id"]})
    return {"user_id": row["user_id"], "email": row["email"], "purpose": row["purpose"]}


def update_user(engine: Engine, user_id: int, role: str | None = None, is_active: bool | None = None,
                display_name: str | None = None) -> dict:
    if role is not None and role not in ROLES:
        raise AccountError(f"Role must be one of {', '.join(ROLES)}.")
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(734201)"))
        cur = conn.execute(text("SELECT id, email, role, is_active FROM ops.app_users WHERE id = :u FOR UPDATE"),
                           {"u": user_id}).mappings().first()
        if not cur:
            raise LookupError("User not found")
        demoting_admin = cur["role"] == "admin" and ((role and role != "admin") or is_active is False)
        if demoting_admin:
            others = conn.execute(text("""SELECT count(*) FROM ops.app_users
                                          WHERE role = 'admin' AND is_active AND id <> :u"""), {"u": user_id}).scalar()
            if not others:
                raise AccountError("This is the last active administrator; promote another account first.")
        conn.execute(text("""UPDATE ops.app_users SET role = coalesce(:r, role), is_active = coalesce(:a, is_active),
                                 display_name = coalesce(:n, display_name) WHERE id = :u"""),
                     {"r": role, "a": is_active, "n": display_name, "u": user_id})
        if (role and role != cur["role"]) or is_active is False:
            conn.execute(text("UPDATE ops.account_tokens SET used_at=now() WHERE user_id=:u AND used_at IS NULL"),
                         {"u": user_id})
            conn.execute(text("UPDATE ops.auth_sessions SET revoked_at = now() WHERE user_id = :u AND revoked_at IS NULL"),
                         {"u": user_id})
    return {"id": user_id, "email": cur["email"], "previous_role": cur["role"], "previous_active": cur["is_active"]}


def list_users(engine: Engine) -> list[dict]:
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(text("""
            SELECT id, email, display_name, role, is_active, password_hash IS NOT NULL AS has_password,
                   locked_until > now() AS locked, last_login_at, created_at, password_changed_at
            FROM ops.app_users ORDER BY id""")).mappings()]


def list_audit(engine: Engine, limit: int = 100, action: str | None = None) -> list[dict]:
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(text("""
            SELECT id, created_at, actor_email, action, outcome, target, ip, details FROM ops.audit_events
            WHERE (CAST(:a AS text) IS NULL OR action = :a) ORDER BY id DESC LIMIT :l"""),
            {"a": action, "l": limit}).mappings()]


# ------------------------------------------------------------------------------ sessions
def authenticate(engine: Engine, settings: Settings, email: str, password: str, ip: str | None,
                 user_agent: str | None) -> tuple[str, str, CurrentUser]:
    """Verify credentials and open a session. Returns (session token, CSRF token, user)."""
    try:
        email = normalise_email(email)
    except AccountError:
        verify_password(None, password or "")  # same work as a real attempt
        raise AuthError() from None
    with engine.begin() as conn:
        u = conn.execute(text("""SELECT id, email, display_name, role, password_hash, is_active, failed_attempts,
                                        locked_until, password_changed_at
                                 FROM ops.app_users WHERE email = :e FOR UPDATE"""), {"e": email}).mappings().first()
        ok = verify_password(u["password_hash"] if u else None, password or "")
        if not u or not u["is_active"] or u["password_hash"] is None:
            raise AuthError()
        if u["locked_until"] is not None and u["locked_until"] > _now():
            raise AuthError(code="account_locked")
        failure: AuthError | None = None
        if not ok:
            failures = u["failed_attempts"] + 1
            lock = failures >= settings.login_max_failures
            conn.execute(text("""UPDATE ops.app_users SET failed_attempts = :f,
                                     locked_until = CASE WHEN :lock THEN now() + make_interval(mins => :m)
                                                         ELSE locked_until END WHERE id = :u"""),
                         {"f": 0 if lock else failures, "lock": lock, "m": settings.login_lockout_minutes, "u": u["id"]})
            # Raised after the commit below, so the failure counter is persisted.
            failure = AuthError(code="account_locked_now" if lock else "invalid_credentials")
        else:
            new_hash = hash_password(password) if needs_rehash(u["password_hash"]) else None
            conn.execute(text("""UPDATE ops.app_users SET failed_attempts = 0, locked_until = NULL, last_login_at = now(),
                                     password_hash = coalesce(:h, password_hash) WHERE id = :u"""),
                         {"h": new_hash, "u": u["id"]})
            session, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            conn.execute(text("""INSERT INTO ops.auth_sessions (token_hash, user_id, csrf_hash, expires_at, ip, user_agent)
                                 VALUES (:t, :u, :c, now() + make_interval(hours => :h), :ip, :ua)"""),
                         {"t": token_hash(session), "u": u["id"], "c": token_hash(csrf),
                          "h": settings.session_absolute_hours, "ip": ip, "ua": (user_agent or "")[:300] or None})
            # Housekeeping: forget sessions that ended more than a day ago.
            conn.execute(text("""DELETE FROM ops.auth_sessions
                                 WHERE coalesce(revoked_at, expires_at) < now() - interval '1 day'"""))
    if failure:
        raise failure
    user = CurrentUser(u["id"], u["email"], u["display_name"], u["role"],
                       _expired_password(settings, u["password_changed_at"]), token_hash(session), token_hash(csrf))
    return session, csrf, user


def resolve_session(engine: Engine, settings: Settings, session_token: str | None) -> CurrentUser | None:
    if not session_token or len(session_token) > 200:
        return None
    h = token_hash(session_token)
    with engine.connect() as conn:
        r = conn.execute(text("""
            SELECT s.csrf_hash, s.last_seen_at, u.id, u.email, u.display_name, u.role, u.password_changed_at
            FROM ops.auth_sessions s JOIN ops.app_users u ON u.id = s.user_id
            WHERE s.token_hash = :h AND s.revoked_at IS NULL AND s.expires_at > now() AND u.is_active
              AND s.last_seen_at > now() - make_interval(mins => :idle)"""),
            {"h": h, "idle": settings.session_idle_minutes}).mappings().first()
    if not r:
        return None
    if r["last_seen_at"] < _now() - _LAST_SEEN_WRITE_INTERVAL:
        with engine.begin() as conn:
            conn.execute(text("UPDATE ops.auth_sessions SET last_seen_at = now() WHERE token_hash = :h"), {"h": h})
    return CurrentUser(r["id"], r["email"], r["display_name"], r["role"],
                       _expired_password(settings, r["password_changed_at"]), h, r["csrf_hash"])


def revoke_session(engine: Engine, session_hash: str) -> None:
    with engine.begin() as conn:
        conn.execute(text("UPDATE ops.auth_sessions SET revoked_at = now() WHERE token_hash = :h AND revoked_at IS NULL"),
                     {"h": session_hash})


def change_password(engine: Engine, settings: Settings, user: CurrentUser, current: str, new: str) -> None:
    """Change the user's password; every other session of the user is ended."""
    with engine.begin() as conn:
        stored = conn.execute(text("SELECT password_hash FROM ops.app_users WHERE id = :u FOR UPDATE"),
                              {"u": user.id}).scalar()
        if not verify_password(stored, current or ""):
            raise AuthError("The current password is not correct.", "invalid_current_password")
        if verify_password(stored, new or ""):
            raise AccountError("The new password must be different from the current one.")
        check_policy(new, settings.password_min_length, user.email)
        conn.execute(text("UPDATE ops.account_tokens SET used_at=now() WHERE user_id=:u AND used_at IS NULL"),
                     {"u": user.id})
        conn.execute(text("UPDATE ops.app_users SET password_hash = :p, password_changed_at = now() WHERE id = :u"),
                     {"p": hash_password(new), "u": user.id})
        conn.execute(text("""UPDATE ops.auth_sessions SET revoked_at = now()
                             WHERE user_id = :u AND revoked_at IS NULL AND token_hash <> :h"""),
                     {"u": user.id, "h": user.session_hash or ""})
