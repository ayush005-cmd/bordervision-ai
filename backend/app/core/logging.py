"""Logging setup with optional structured (JSON) output.

Records emitted through `log_event` carry their key/value fields in `record.fields`.
The text format appends them as `key=value`; the JSON format emits one object per
line. Plain `logger.info("...")` calls keep working unchanged in both formats.
"""
from __future__ import annotations

import json
import logging
from typing import Any

import re

_USERINFO = re.compile(r"(\w+://)[^/\s:@]+:[^/\s]*@")
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}")
_ASSIGN = re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key|authorization|bv_session)(['\"]?\s*[:=]\s*['\"]?)[^\s,'\"&;}]+")


def redact(text: str) -> str:
    """Mask credentials that could reach a log line by accident: URL user:password, Bearer tokens, password=/token=/cookie values."""
    text = _USERINFO.sub(r"\1", text)
    text = _BEARER.sub(r"\1 [hidden]", text)
    return _ASSIGN.sub(r"\1\2[hidden]", text)


class RedactFilter(logging.Filter):
    """Defence in depth (Milestone 12): the code never logs secrets on purpose; this catches an accidental one in a message or field."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            clean = redact(msg)
            if clean != msg:
                record.msg, record.args = clean, None
            fields = getattr(record, "fields", None)
            if fields:
                record.fields = {k: (redact(v) if isinstance(v, str) else v) for k, v in fields.items()}
        except Exception:                      # pragma: no cover - a filter must never break logging
            pass
        return True


TEXT_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def _fields(record: logging.LogRecord) -> dict[str, Any]:
    return getattr(record, "fields", None) or {}


class TextFormatter(logging.Formatter):
    def __init__(self) -> None:
        super().__init__(TEXT_FORMAT)

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        fields = _fields(record)
        if fields:
            line += " " + " ".join(f"{k}={v!r}" for k, v in fields.items())
        return line


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "event": getattr(record, "event", None) or record.getMessage(),
        }
        payload.update(_fields(record))
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(log_format: str = "text", level: int = logging.INFO) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter() if log_format == "json" else TextFormatter())
    handler.addFilter(RedactFilter())
    try:                                   # imported lazily: app.core.http imports this module
        from app.core.http import RequestIdFilter
        handler.addFilter(RequestIdFilter())
    except Exception:                      # pragma: no cover - logging must never fail to configure
        pass
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)


def log_event(logger: logging.Logger, level: int, event: str, *, exc_info: bool = False, **fields: Any) -> None:
    """Structured log record: a stable `event` name plus key/value fields."""
    logger.log(level, event, extra={"event": event, "fields": fields}, exc_info=exc_info)
