"""FastAPI dependencies: authentication, CSRF protection and role checks."""

from __future__ import annotations

import hmac
from collections.abc import Callable

from fastapi import Depends, HTTPException, Request, status

from app.auth.service import CurrentUser, resolve_session, token_hash
from app.core.config import Settings, get_settings
from app.database.session import get_app_engine

SESSION_COOKIE = "aeip_session"
CSRF_COOKIE = "aeip_csrf"
CSRF_HEADER = "X-CSRF-Token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
API_KEY_USER = CurrentUser(id=0, email="service:api-key", display_name="Service (X-API-Key)", role="analyst",
                           password_change_required=False, via_api_key=True)


def _error(code: int, kind: str, message: str) -> HTTPException:
    return HTTPException(code, detail={"code": kind, "message": message})


def _api_key_user(request: Request, settings: Settings) -> CurrentUser | None:
    supplied = request.headers.get("x-api-key")
    configured = settings.admin_api_key.get_secret_value() if settings.admin_api_key else ""
    if supplied and configured and hmac.compare_digest(supplied.encode(), configured.encode()):
        if request.method != "GET" or request.url.path != "/api/v1/pipeline/runs":
            raise _error(403, "forbidden", "Service credentials are limited to pipeline status.")
        return API_KEY_USER
    return None


def current_user(request: Request) -> CurrentUser:
    """The authenticated user (session cookie, or the service API key). Raises 401 otherwise."""
    cached = getattr(request.state, "user", None)
    if cached is not None:
        return cached
    settings = get_settings()
    user = _api_key_user(request, settings) or resolve_session(get_app_engine(), settings,
                                                               request.cookies.get(SESSION_COOKIE))
    if user is None:
        raise _error(status.HTTP_401_UNAUTHORIZED, "not_authenticated", "Sign in to continue. Your session may have "
                                                                         "expired.")
    if request.method not in SAFE_METHODS and not user.via_api_key:
        supplied = request.headers.get(CSRF_HEADER, "")
        if not supplied or not user.csrf_hash or not hmac.compare_digest(token_hash(supplied), user.csrf_hash):
            raise _error(status.HTTP_403_FORBIDDEN, "csrf_failed", "The request is missing a valid CSRF token. Reload "
                                                                   "the page and try again.")
    request.state.user = user
    return user


def active_user(user: CurrentUser = Depends(current_user)) -> CurrentUser:
    """Authenticated and not blocked by an expired password."""
    if user.password_change_required:
        raise _error(status.HTTP_403_FORBIDDEN, "password_change_required",
                     "Your password has expired. Change it to continue.")
    return user


def require_role(role: str) -> Callable[..., CurrentUser]:
    def dep(user: CurrentUser = Depends(active_user)) -> CurrentUser:
        if not user.has_role(role):
            raise _error(status.HTTP_403_FORBIDDEN, "forbidden", f"This action needs the {role} role.")
        return user

    dep.__name__ = f"require_{role}"
    return dep


require_viewer = require_role("viewer")
require_analyst = require_role("analyst")
require_admin_role = require_role("admin")


def client_ip(request: Request) -> str | None:
    """Client address for rate limits and the audit log.

    Behind ``TRUSTED_PROXY_HOPS`` proxies, take the entry the outermost trusted proxy appended to
    X-Forwarded-For (counted from the right); entries further left are client-supplied and ignored.
    """
    hops = get_settings().trusted_proxy_hops
    if hops:
        parts = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
        if len(parts) >= hops:
            return parts[-hops][:64]
    return request.client.host if request.client else None
