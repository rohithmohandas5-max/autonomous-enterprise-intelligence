"""Sign-in, sign-out, password management and administration of accounts and the audit log."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from app.auth import service as auth
from app.auth.deps import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    client_ip,
    current_user,
    require_admin_role,
)
from app.auth.passwords import MAX_PASSWORD_LENGTH, PasswordPolicyError
from app.auth.service import AccountError, AuthError, CurrentUser
from app.core.config import get_settings
from app.core.security import enforce
from app.database.session import get_app_engine as get_engine

router = APIRouter()


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)
    new_password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


class TokenCompletion(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


class NewUser(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    role: Literal["admin", "analyst", "viewer"]
    display_name: str | None = Field(default=None, max_length=120)


class UserUpdate(BaseModel):
    role: Literal["admin", "analyst", "viewer"] | None = None
    is_active: bool | None = None
    display_name: str | None = Field(default=None, max_length=120)


def _set_session_cookies(response: Response, session: str, csrf: str) -> None:
    s = get_settings()
    max_age = s.session_absolute_hours * 3600
    response.set_cookie(SESSION_COOKIE, session, max_age=max_age, httponly=True, secure=s.cookie_secure,
                        samesite="strict", path="/")
    # Readable by the page's own script (double-submit), useless to another origin.
    response.set_cookie(CSRF_COOKIE, csrf, max_age=max_age, httponly=False, secure=s.cookie_secure,
                        samesite="strict", path="/")


def _clear_session_cookies(response: Response) -> None:
    s = get_settings()
    for name in (SESSION_COOKIE, CSRF_COOKIE):
        response.delete_cookie(name, path="/", secure=s.cookie_secure, samesite="strict")


def _bad_request(exc: Exception, code: str = "invalid_request") -> HTTPException:
    return HTTPException(400, detail={"code": code, "message": str(exc)})


# ------------------------------------------------------------------ session
@router.post("/auth/login", tags=["auth"])
def login(req: LoginRequest, request: Request, response: Response) -> dict:
    settings, engine, ip = get_settings(), get_engine(), client_ip(request)
    enforce("login", ip, settings.login_rate_limit_per_minute)
    try:
        session, csrf, user = auth.authenticate(engine, settings, req.email, req.password, ip,
                                                request.headers.get("user-agent"))
    except AuthError as exc:
        auth.audit(engine, "login", "failure", target=req.email.strip().lower()[:254], ip=ip,
                   details={"reason": exc.code})
        raise HTTPException(401, detail={"code": "invalid_credentials", "message": exc.message}) from exc
    _set_session_cookies(response, session, csrf)
    auth.audit(engine, "login", "success", actor=user, ip=ip)
    return {"user": user.public(), "csrf_token": csrf, "session_idle_minutes": settings.session_idle_minutes}


@router.post("/auth/logout", tags=["auth"])
def logout(request: Request, response: Response, user: CurrentUser = Depends(current_user)) -> dict:
    if user.session_hash:
        auth.revoke_session(get_engine(), user.session_hash)
    _clear_session_cookies(response)
    auth.audit(get_engine(), "logout", actor=user, ip=client_ip(request))
    return {"status": "signed_out"}


@router.get("/auth/me", tags=["auth"])
def me(user: CurrentUser = Depends(current_user)) -> dict:
    s = get_settings()
    return {"user": user.public(), "session_idle_minutes": s.session_idle_minutes}


@router.get("/auth/policy", tags=["auth"])
def password_policy() -> dict:
    s = get_settings()
    return {"min_length": s.password_min_length, "max_length": MAX_PASSWORD_LENGTH,
            "max_age_days": s.password_max_age_days or None, "self_registration": False,
            "recovery": "An administrator issues a one-time reset link. E-mail delivery is not configured."}


@router.post("/auth/password", tags=["auth"])
def change_password(req: PasswordChange, request: Request, user: CurrentUser = Depends(current_user)) -> dict:
    engine = get_engine()
    if user.via_api_key:
        raise HTTPException(400, detail={"code": "invalid_request", "message": "The service key has no password."})
    enforce("password", client_ip(request), get_settings().login_rate_limit_per_minute)
    try:
        auth.change_password(engine, get_settings(), user, req.current_password, req.new_password)
    except AuthError as exc:
        auth.audit(engine, "password_change", "failure", actor=user, ip=client_ip(request))
        raise HTTPException(400, detail={"code": exc.code, "message": exc.message}) from exc
    except (AccountError, PasswordPolicyError) as exc:
        raise _bad_request(exc, "password_policy") from exc
    auth.audit(engine, "password_change", actor=user, ip=client_ip(request))
    return {"status": "changed", "other_sessions_ended": True}


@router.post("/auth/account-token", tags=["auth"])
def complete_account_token(req: TokenCompletion, request: Request) -> dict:
    """Set a password with a one-time invitation or reset link issued by an administrator."""
    engine, ip = get_engine(), client_ip(request)
    enforce("account_token", ip, get_settings().login_rate_limit_per_minute)
    try:
        out = auth.consume_account_token(engine, get_settings(), req.token, req.new_password)
    except PasswordPolicyError as exc:
        raise _bad_request(exc, "password_policy") from exc
    except AccountError as exc:
        auth.audit(engine, "account_token_use", "failure", ip=ip)
        raise _bad_request(exc, "invalid_token") from exc
    auth.audit(engine, f"{out['purpose']}_completed", actor_email=out["email"], target=out["email"], ip=ip)
    return {"status": "password_set", "email": out["email"]}


# ------------------------------------------------------------------ administration
def _link(token: str, purpose: str) -> str:
    base = get_settings().public_base_url.rstrip("/")
    # The token travels in the URL fragment, so it never reaches server or proxy logs.
    return f"{base}/account/setup#purpose={purpose}&token={token}"


@router.get("/admin/users", tags=["admin"])
def users(_: CurrentUser = Depends(require_admin_role)) -> list[dict]:
    return auth.list_users(get_engine())


@router.post("/admin/users", tags=["admin"], status_code=201)
def create_user(req: NewUser, request: Request, admin: CurrentUser = Depends(require_admin_role)) -> dict:
    engine, settings = get_engine(), get_settings()
    try:
        uid = auth.create_user(engine, settings, req.email, req.role, req.display_name,
                               created_by=admin.id or None)
    except AccountError as exc:
        raise _bad_request(exc) from exc
    token = auth.issue_account_token(engine, settings, uid, "invite", admin.id or None)
    auth.audit(engine, "user_create", actor=admin, target=req.email.strip().lower(), ip=client_ip(request),
               details={"role": req.role})
    return {"id": uid, "email": req.email.strip().lower(), "role": req.role, "invite_url": _link(token, "invite"),
            "invite_expires_minutes": settings.account_token_ttl_minutes,
            "note": "Share this one-time link with the user over a trusted channel. It is shown only once."}


@router.patch("/admin/users/{user_id}", tags=["admin"])
def update_user(user_id: int, req: UserUpdate, request: Request,
                admin: CurrentUser = Depends(require_admin_role)) -> dict:
    if user_id == admin.id and (req.role not in (None, "admin") or req.is_active is False):
        raise HTTPException(400, detail={"code": "invalid_request",
                                         "message": "You cannot remove your own administrator access."})
    try:
        before = auth.update_user(get_engine(), user_id, req.role, req.is_active, req.display_name)
    except LookupError as exc:
        raise HTTPException(404, detail={"code": "not_found", "message": "User not found"}) from exc
    except AccountError as exc:
        raise _bad_request(exc) from exc
    auth.audit(get_engine(), "user_update", actor=admin, target=before["email"], ip=client_ip(request),
               details={"role": [before["previous_role"], req.role], "active": [before["previous_active"],
                                                                                req.is_active]})
    return {"status": "updated", "id": user_id}


@router.post("/admin/users/{user_id}/reset", tags=["admin"])
def issue_reset(user_id: int, request: Request, admin: CurrentUser = Depends(require_admin_role)) -> dict:
    engine, settings = get_engine(), get_settings()
    target = next((u for u in auth.list_users(engine) if u["id"] == user_id), None)
    if not target:
        raise HTTPException(404, detail={"code": "not_found", "message": "User not found"})
    purpose = "reset" if target["has_password"] else "invite"
    token = auth.issue_account_token(engine, settings, user_id, purpose, admin.id or None)
    auth.audit(engine, f"{purpose}_link_issued", actor=admin, target=target["email"], ip=client_ip(request))
    return {"id": user_id, "email": target["email"], "url": _link(token, purpose),
            "expires_minutes": settings.account_token_ttl_minutes,
            "note": "One-time link, shown only once. The current password keeps working until the link is used."}


@router.get("/admin/audit", tags=["admin"])
def audit_log(limit: int = Query(100, ge=1, le=1000), action: str | None = Query(None, max_length=60),
              _: CurrentUser = Depends(require_admin_role)) -> list[dict]:
    return auth.list_audit(get_engine(), limit, action)
