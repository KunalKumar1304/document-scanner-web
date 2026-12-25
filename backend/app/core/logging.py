"""Structured JSON logging with correlation IDs and recursive redaction (SEC-11)."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

correlation_id_ctx: ContextVar[str] = ContextVar("correlation_id", default="-")

_MAX_SANITIZE_DEPTH = 8

# Patterns that must never appear unredacted in logs or error details.
_SENSITIVE_KEY_SUBSTRINGS = (
    "image_bytes",
    "raw_bytes",
    "payload",
    "base64",
    "ocr_text",
    "extracted_text",
    "filename",
    "file_name",
    "file_path",
    "filepath",
    "authorization",
    "cookie",
    "token",
    "session_token",
    "csrf",
    "credential",
    "secret",
    "password",
    "api_key",
    "private_key",
    "exif",
    "gps",
)

_DATA_URI_RE = re.compile(r"data:image/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=]+")
_LONG_BASE64_RE = re.compile(r"[A-Za-z0-9+/]{120,}={0,2}")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-~+/]+=*")
_WIN_PATH_RE = re.compile(r"(?i)\b[A-Z]:\\(?:[^\s\"'<>|]+\\)*[^\s\"'<>|]*")
_UNC_PATH_RE = re.compile(r"\\\\[A-Za-z0-9._-]+\\[^\s\"'<>|]+")
_POSIX_SENSITIVE_PATH_RE = re.compile(
    r"(?:^|(?<=[\s\"'(=:,]))/(?:tmp|var|home|Users|etc|proc|opt|root|app|srv)/[^\s\"')},;]*"
)


def sanitize_string(value: str, *, scrub_paths: bool = False) -> str:
    """Redact base64 image payloads, bearer tokens, and optionally paths."""
    cleaned = _DATA_URI_RE.sub("[REDACTED_IMAGE_DATA_URI]", value)
    cleaned = _BEARER_RE.sub("Bearer [REDACTED]", cleaned)
    cleaned = _LONG_BASE64_RE.sub("[REDACTED_BASE64]", cleaned)
    if scrub_paths:
        cleaned = _WIN_PATH_RE.sub("[REDACTED_PATH]", cleaned)
        cleaned = _UNC_PATH_RE.sub("[REDACTED_PATH]", cleaned)
        cleaned = _POSIX_SENSITIVE_PATH_RE.sub("[REDACTED_PATH]", cleaned)
    return cleaned


def contains_sensitive_pattern(value: str) -> bool:
    """Return True if a string contains paths, data URIs, bearer tokens, or base64."""
    return bool(
        _DATA_URI_RE.search(value)
        or _BEARER_RE.search(value)
        or _LONG_BASE64_RE.search(value)
        or _WIN_PATH_RE.search(value)
        or _UNC_PATH_RE.search(value)
        or _POSIX_SENSITIVE_PATH_RE.search(value)
    )


def _is_sensitive_key(key: object) -> bool:
    lower_key = str(key).lower()
    return any(sub in lower_key for sub in _SENSITIVE_KEY_SUBSTRINGS)


def _sanitize_value(
    value: Any,
    *,
    depth: int,
    max_depth: int,
    seen: set[int],
    scrub_paths: bool,
) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"[REDACTED_BYTES:{len(value)}]"
    if isinstance(value, str):
        return sanitize_string(value, scrub_paths=scrub_paths)
    if depth >= max_depth:
        return "[TRUNCATED_DEPTH]"

    obj_id = id(value)
    if isinstance(value, (Mapping, list, tuple, set, frozenset)):
        if obj_id in seen:
            return "[CYCLE]"
        seen.add(obj_id)
        try:
            if isinstance(value, Mapping):
                result: dict[str, Any] = {}
                for k, v in value.items():
                    safe_key = sanitize_string(str(k), scrub_paths=scrub_paths)
                    if _is_sensitive_key(k):
                        result[safe_key] = "[REDACTED]"
                    else:
                        result[safe_key] = _sanitize_value(
                            v,
                            depth=depth + 1,
                            max_depth=max_depth,
                            seen=seen,
                            scrub_paths=scrub_paths,
                        )
                return result
            if isinstance(value, (list, tuple)):
                return [
                    _sanitize_value(
                        item,
                        depth=depth + 1,
                        max_depth=max_depth,
                        seen=seen,
                        scrub_paths=scrub_paths,
                    )
                    for item in value
                ]
            # set / frozenset -> JSON-serializable list of sanitized items
            return [
                _sanitize_value(
                    item,
                    depth=depth + 1,
                    max_depth=max_depth,
                    seen=seen,
                    scrub_paths=scrub_paths,
                )
                for item in value
            ]
        finally:
            seen.discard(obj_id)

    # Never call arbitrary __str__/__repr__ on unknown objects that may hold secrets.
    return f"[REDACTED_OBJECT:{type(value).__name__}]"


def sanitize_mapping(
    data: Mapping[str, Any],
    *,
    scrub_paths: bool = False,
    max_depth: int = _MAX_SANITIZE_DEPTH,
) -> dict[str, Any]:
    """Recursively redact sensitive fields and values from structured data."""
    sanitized = _sanitize_value(
        data,
        depth=0,
        max_depth=max_depth,
        seen=set(),
        scrub_paths=scrub_paths,
    )
    if isinstance(sanitized, dict):
        return sanitized
    return {"value": sanitized}


def redact_filename(filename: str | None) -> str:
    """Return a non-PII diagnostic summary of an uploaded filename."""
    if not filename:
        return "none"
    _, dot, ext = filename.rpartition(".")
    if dot and ext.isalnum() and len(ext) <= 8:
        return f"redacted.{ext.lower()}"
    return "redacted"


class StructuredJsonFormatter(logging.Formatter):
    """Emit structured JSON log entries with correlation ID and redaction."""

    _RESERVED_ATTRS = frozenset(
        {
            "args",
            "asctime",
            "created",
            "exc_info",
            "exc_text",
            "filename",
            "funcName",
            "levelname",
            "levelno",
            "lineno",
            "module",
            "msecs",
            "message",
            "msg",
            "name",
            "pathname",
            "process",
            "processName",
            "relativeCreated",
            "stack_info",
            "thread",
            "threadName",
            "taskName",
        }
    )

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "correlation_id": getattr(
                record, "correlation_id", correlation_id_ctx.get()
            ),
            "message": sanitize_string(record.getMessage()),
        }

        extra_fields = {
            key: value
            for key, value in record.__dict__.items()
            if key not in self._RESERVED_ATTRS and not key.startswith("_")
        }
        if extra_fields:
            payload["fields"] = sanitize_mapping(extra_fields)

        if record.exc_info and record.exc_info[0] is not None:
            payload["exception_type"] = record.exc_info[0].__name__

        # All nested values are already strictly converted to JSON-safe primitives.
        return json.dumps(payload)


def configure_logging(level: str = "INFO") -> None:
    """Configure root application logger with structured JSON output."""
    root_logger = logging.getLogger("app")
    root_logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not any(
        isinstance(h.formatter, StructuredJsonFormatter) for h in root_logger.handlers
    ):
        handler = logging.StreamHandler()
        handler.setFormatter(StructuredJsonFormatter())
        root_logger.addHandler(handler)
    root_logger.propagate = False
