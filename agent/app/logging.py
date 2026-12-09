"""Secret-safe structured JSON logging utilities."""

import json
import logging
import re
from datetime import datetime, timezone
from typing import Iterable

_KEY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"gsk_[0-9A-Za-z]{16,}"),
    re.compile(r"sk-or-v1-[0-9A-Za-z]{16,}"),
    re.compile(r"(?i)(api[_-]?key|token|password|secret)\s*[:=]\s*['\"]?[^\s,'\";}]+"),
    re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^:\s/]+:)([^@\s/]+)(@)"),
)


def scrub_secrets(text: str, explicit_secrets: Iterable[str] = ()) -> str:
    """Redact known API keys, DB credentials, and explicit secrets from log strings."""
    result = text
    for secret in explicit_secrets:
        s = secret.strip()
        if len(s) >= 4 and s in result:
            result = result.replace(s, "***REDACTED***")
    for idx, pattern in enumerate(_KEY_PATTERNS):
        if idx == 5:
            result = pattern.sub(r"\1***REDACTED***\3", result)
        elif idx == 4:
            result = pattern.sub(r"\1=***REDACTED***", result)
        else:
            result = pattern.sub("***REDACTED***", result)
    return result


class SecretRedactionFilter(logging.Filter):
    """Filter ensuring neither log messages nor structured extras leak configured secrets."""

    def __init__(self, explicit_secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._secrets = tuple(s for s in explicit_secrets if s and len(s.strip()) >= 4)

    def _scrub_value(self, value: object) -> object:
        if isinstance(value, str):
            return scrub_secrets(value, self._secrets)
        if isinstance(value, dict):
            return {k: self._scrub_value(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._scrub_value(v) for v in value]
        return value

    def filter(self, record: logging.LogRecord) -> bool:
        msg_text = record.getMessage()
        record.msg = scrub_secrets(msg_text, self._secrets)
        record.args = ()
        extra_data = getattr(record, "extra_data", None)
        if extra_data is not None:
            record.extra_data = self._scrub_value(extra_data)
        return True


class StructuredJsonFormatter(logging.Formatter):
    """Single-line JSON log formatter safe for container stdout/stderr."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra_data = getattr(record, "extra_data", None)
        if isinstance(extra_data, dict):
            payload["context"] = extra_data
        if record.exc_info:
            payload["exception"] = scrub_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO", explicit_secrets: Iterable[str] = ()) -> logging.Logger:
    """Configure root agent logger with secret redaction and structured JSON formatting."""
    logger = logging.getLogger("trackaroo_agent")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.handlers.clear()
    logger.propagate = False

    handler = logging.StreamHandler()
    handler.setFormatter(StructuredJsonFormatter())
    handler.addFilter(SecretRedactionFilter(explicit_secrets))
    logger.addHandler(handler)
    return logger
