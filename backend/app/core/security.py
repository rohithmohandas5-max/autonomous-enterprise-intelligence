"""Request rate limiting and HTTP security headers.

The limiter is an in-memory sliding window per client IP and bucket. With several API instances
(Cloud Run scales out) each instance enforces its own window, so the effective limit is at most
``limit x instances``; the deployment caps instances, and the security-critical limits (login
lockout, the AI budget) are enforced in PostgreSQL and therefore global.
"""

from __future__ import annotations

import threading
import time
from collections import deque

from fastapi import HTTPException

# Everything the API returns is JSON or a download: no scripts, frames or plugins are ever needed.
API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
# The SPA (served by the API in the single-container deployment): own origin only.
# Recharts sets inline style attributes, so style-src needs 'unsafe-inline'; scripts do not.
SPA_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
           "font-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; "
           "form-action 'self'")
DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()
        self._last_sweep = time.monotonic()

    def hit(self, bucket: str, key: str, limit: int, window_s: float = 60.0) -> float | None:
        """Record a request. Returns None when allowed, else the seconds until a slot frees up."""
        if limit <= 0:
            return None
        now = time.monotonic()
        with self._lock:
            q = self._hits.setdefault((bucket, key), deque())
            while q and q[0] <= now - window_s:
                q.popleft()
            if len(q) >= limit:
                return max(0.0, q[0] + window_s - now)
            q.append(now)
            if now - self._last_sweep > 300:  # keep memory bounded
                self._last_sweep = now
                for k in [k for k, v in self._hits.items() if not v or v[-1] <= now - window_s]:
                    self._hits.pop(k, None)
        return None

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()


def enforce(bucket: str, key: str | None, limit: int, window_s: float = 60.0) -> None:
    wait = limiter.hit(bucket, key or "unknown", limit, window_s)
    if wait is not None:
        raise HTTPException(429, detail={"code": "rate_limited",
                                         "message": "Too many requests. Please wait a moment and try again."},
                            headers={"Retry-After": str(int(wait) + 1)})


def security_headers(path: str, production: bool) -> dict[str, str]:
    is_api = path.startswith("/api/")
    is_docs = path.startswith(DOCS_PATHS)
    headers = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
        "Cross-Origin-Opener-Policy": "same-origin",
    }
    if is_api:
        headers["Content-Security-Policy"] = API_CSP
        headers["Cache-Control"] = "no-store"
    elif not is_docs:  # Swagger UI loads its assets from a CDN; it keeps FastAPI's defaults
        headers["Content-Security-Policy"] = SPA_CSP
    if production:
        headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return headers
