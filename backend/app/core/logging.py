"""Logging to stdout: plain text locally, one JSON object per line for Cloud Logging.

A redaction filter masks anything that looks like a credential (Google API keys, bearer tokens,
passwords in connection URLs, session/CSRF/API-key values) in every record, whatever logger it
comes from. Secrets are also never passed to loggers on purpose; this is the safety net.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime

_PATTERNS = [
    (re.compile(r"(?i)(password\s+)'(?:''|[^'])*'"), r"\1'[REDACTED]'"),
    (re.compile(r"(?i)\b[\w.+-]+@[\w.-]+\.\w+"), "[REDACTED_EMAIL]"),
    (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-~+/=]{8,}"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(postgres(?:ql)?(?:\+\w+)?://[^:/@\s]+:)[^@\s]+@"), r"\1[REDACTED]@"),
    (re.compile(r"(?i)((?:password|passwd|pwd|secret|api[_-]?key|x-goog-api-key|x-api-key|token|aeip_session|"
                r"aeip_csrf|x-csrf-token)[\"']?\s*[:=]\s*[\"']?)[^\s\"',;&]{4,}"), r"\1[REDACTED]"),
]


def redact(message: str) -> str:
    for pattern, repl in _PATTERNS:
        message = pattern.sub(repl, message)
    return message


def _safe_field(value):
    if isinstance(value, dict):
        return {k: "[REDACTED]" if re.search("password|secret|token|cookie|key|authorization", str(k), re.I)
                else _safe_field(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_safe_field(v) for v in value]
    return redact(value) if isinstance(value, str) else value


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001 - a bad format string must not break logging
            msg = str(record.msg)
        clean = redact(msg)
        if clean != msg or record.args:
            record.msg, record.args = clean, None
        if record.exc_info and not record.exc_text:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        elif record.exc_text:
            record.exc_text = redact(record.exc_text)
        return True


class JsonFormatter(logging.Formatter):
    """Fields understood by Cloud Logging: severity, message, time, plus structured extras."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "severity": record.levelname,
            "message": record.getMessage(),
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "logger": record.name,
        }
        for key in ("http", "request_id", "user", "event", "ai"):
            value = getattr(record, key, None)
            if value is not None:
                entry[key] = _safe_field(value)
        if record.exc_text:
            entry["stack_trace"] = record.exc_text
        return json.dumps(entry, default=str)


def configure_logging(level: str = "INFO", fmt: str = "text") -> None:
    root = logging.getLogger()
    if any(getattr(h, "_aeip", False) for h in root.handlers):
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter() if fmt == "json" else
                         logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(RedactingFilter())
    handler._aeip = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(level.upper())
    for noisy in ("httpx", "matplotlib", "fontTools", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
