"""
OpenDataLens — Structured Application Logging & Security Scrubbing Engine
Phase 7.4: Production JSON Log Formatter, Context Injection, and Secret Redaction
"""

import os
import re
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

# Sensitive Key Patterns (Redacted in logs)
SENSITIVE_KEY_PATTERN = re.compile(
    r"(password|secret|admin_key|token|authorization|x-admin-key|x-share-password|x-session-id|cookie|api_key)",
    re.IGNORECASE,
)

# Sensitive In-Text Patterns (e.g. Bearer tokens, Admin keys)
BEARER_PATTERN = re.compile(r"(bearer\s+)([a-zA-Z0-9_\-\.]+)", re.IGNORECASE)
ADMIN_KEY_INLINE_PATTERN = re.compile(r"((?:admin[-_]?key|secret[-_]?key)\s*[:=]\s*)([^\s,;&]+)", re.IGNORECASE)
HEX_SECRET_PATTERN = re.compile(r"(?<!job_)(?<![a-fA-F0-9-])([0-9a-fA-F]{32,64})(?![a-fA-F0-9-])")


def mask_session_id(session_id: Optional[str]) -> Optional[str]:
    """
    Masks session ID to prevent sensitive token/HMAC leakage while preserving trace correlation.
    Example: 'sess_9f8e7d6c5b4a3210' -> 'sess_9...3210'
    """
    if not session_id or not isinstance(session_id, str):
        return None
    s = session_id.strip()
    if len(s) <= 8:
        return "sess_***"
    return f"{s[:6]}...{s[-4:]}"


def sanitize_message_text(message: str) -> str:
    """
    Scrubs tokens, secrets, and admin keys embedded in plain text strings,
    and removes newline injection attacks (CWE-117).
    """
    if not isinstance(message, str):
        message = str(message)

    # Prevent log injection by neutralizing raw CR/LF
    clean = message.replace("\r", " ").replace("\n", " ")

    # Scrub Bearer tokens
    clean = BEARER_PATTERN.sub(r"\1[REDACTED]", clean)

    # Scrub inline admin keys
    clean = ADMIN_KEY_INLINE_PATTERN.sub(r"\1[REDACTED]", clean)

    # Scrub long raw hex secrets (32-64 chars, excluding hyphenated UUIDs & job_ trace prefixes)
    clean = HEX_SECRET_PATTERN.sub("[REDACTED_HEX]", clean)

    return clean


def sanitize_dict_fields(data: Any) -> Any:
    """
    Recursively redacts dictionary keys containing passwords, tokens, or admin secrets.
    """
    if isinstance(data, dict):
        sanitized = {}
        for k, v in data.items():
            if SENSITIVE_KEY_PATTERN.search(str(k)):
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = sanitize_dict_fields(v)
        return sanitized
    elif isinstance(data, list):
        return [sanitize_dict_fields(item) for item in data]
    elif isinstance(data, str):
        return sanitize_message_text(data)
    return data


class StructuredJsonFormatter(logging.Formatter):
    """
    Emits single-line JSON structured log records optimized for container platforms (Render, CloudWatch).
    Includes UTC timestamp, log level, event name, request ID, duration, masked session, and error details.
    """

    def __init__(self, environment: Optional[str] = None):
        super().__init__()
        self.environment = environment or os.getenv("ENVIRONMENT", "production").lower()

    def format(self, record: logging.LogRecord) -> str:
        # UTC ISO Timestamp
        record_dt = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat()

        # Base structured fields
        log_entry: Dict[str, Any] = {
            "timestamp": record_dt,
            "level": record.levelname,
            "logger": record.name,
            "environment": self.environment,
            "message": sanitize_message_text(record.getMessage()),
        }

        # Optional Contextual Fields (injected via extra or middleware)
        if hasattr(record, "event_name") and record.event_name:
            log_entry["event_name"] = str(record.event_name)

        if hasattr(record, "request_id") and record.request_id:
            log_entry["request_id"] = str(record.request_id)

        if hasattr(record, "http_method") and record.http_method:
            log_entry["method"] = str(record.http_method)

        if hasattr(record, "route") and record.route:
            log_entry["route"] = str(record.route)

        if hasattr(record, "status_code") and record.status_code is not None:
            log_entry["status_code"] = int(record.status_code)

        if hasattr(record, "duration_ms") and record.duration_ms is not None:
            log_entry["duration_ms"] = round(float(record.duration_ms), 2)

        if hasattr(record, "session_ref") and record.session_ref:
            log_entry["session_ref"] = mask_session_id(str(record.session_ref))

        if hasattr(record, "error_category") and record.error_category:
            log_entry["error_category"] = str(record.error_category)

        # Exception formatting
        if record.exc_info:
            log_entry["exception"] = {
                "type": record.exc_info[0].__name__ if record.exc_info[0] else "Exception",
                "message": sanitize_message_text(str(record.exc_info[1])),
                "traceback": sanitize_message_text(self.formatException(record.exc_info)),
            }

        # Extra safe metadata
        if hasattr(record, "metadata") and isinstance(record.metadata, dict):
            log_entry["metadata"] = sanitize_dict_fields(record.metadata)

        return json.dumps(log_entry, default=str)


def setup_application_logging() -> logging.Logger:
    """
    Configures application-wide logging with structured JSON format in production
    and standard human-readable format when LOG_FORMAT=text in development.
    """
    log_level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    log_level = getattr(logging, log_level_name, logging.INFO)
    log_format = os.getenv("LOG_FORMAT", "json").lower()
    environment = os.getenv("ENVIRONMENT", "production").lower()

    # Create / get root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # Clear existing handlers to prevent duplicate lines
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(log_level)

    if log_format == "json":
        stream_handler.setFormatter(StructuredJsonFormatter(environment=environment))
    else:
        # Text formatter for local dev debugging
        stream_handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        )

    root_logger.addHandler(stream_handler)
    logger = logging.getLogger("OpenDataLens")
    logger.setLevel(log_level)

    return logger
