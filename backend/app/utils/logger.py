"""Logging utilities with credential/token redaction and in-memory event buffer."""

from __future__ import annotations

import logging
import re
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Deque, List
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

_SENSITIVE_QUERY_KEYS = {
    "token",
    "auth",
    "key",
    "api_key",
    "apikey",
    "password",
    "pass",
    "pwd",
    "secret",
    "signature",
    "sig",
    "cookie",
    "session",
}

_URL_PATTERN = re.compile(r"(rtsp|rtsps|http|https)://[^\s'\"<>]+", re.IGNORECASE)


def sanitize_url(url: str) -> str:
    """Redact embedded credentials and sensitive query parameters from a URL."""
    if not url or "://" not in url:
        return url
    try:
        parsed = urlparse(url)
        netloc = parsed.netloc
        if "@" in netloc:
            _, host_part = netloc.rsplit("@", 1)
            netloc = f"***:***@{host_part}"

        query = parsed.query
        if query:
            pairs = parse_qsl(query, keep_blank_values=True)
            redacted_pairs = [
                (k, "REDACTED" if k.lower() in _SENSITIVE_QUERY_KEYS else v)
                for k, v in pairs
            ]
            query = urlencode(redacted_pairs)

        return urlunparse(
            (parsed.scheme, netloc, parsed.path, parsed.params, query, parsed.fragment)
        )
    except Exception:
        return "[REDACTED_URL]"


def sanitize_log_message(message: str) -> str:
    """Redact any URL credentials or sensitive query params inside a log string."""
    return _URL_PATTERN.sub(lambda m: sanitize_url(m.group(0)), message)


class SanitizingFormatter(logging.Formatter):
    """Formatter that redacts credentials/tokens before writing log lines."""

    def format(self, record: logging.LogRecord) -> str:
        formatted = super().format(record)
        return sanitize_log_message(formatted)


@dataclass(frozen=True)
class LogEntry:
    """Structured log entry for dashboard display."""

    timestamp: str
    level: str
    logger_name: str
    message: str


class InMemoryLogBuffer(logging.Handler):
    """Thread-safe bounded ring buffer for recent system log events."""

    def __init__(self, maxlen: int = 300) -> None:
        super().__init__()
        self._buffer: Deque[LogEntry] = deque(maxlen=maxlen)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = sanitize_log_message(record.getMessage())
            entry = LogEntry(
                timestamp=datetime.fromtimestamp(record.created).strftime("%H:%M:%S"),
                level=record.levelname,
                logger_name=record.name,
                message=msg,
            )
            self._buffer.append(entry)
        except Exception:
            self.handleError(record)

    def get_entries(self, limit: int = 50) -> List[LogEntry]:
        entries = list(self._buffer)
        if limit > 0:
            return entries[-limit:]
        return entries

    def clear(self) -> None:
        self._buffer.clear()


_MEMORY_HANDLER = InMemoryLogBuffer(maxlen=300)
_CONFIGURED = False


def setup_logging(log_dir: Path | str = "logs", level: str = "INFO") -> None:
    """Configure root logger with console, rotating file, and memory buffer."""
    global _CONFIGURED
    if _CONFIGURED:
        return

    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)
    log_file = log_path / "cctv_vision.log"

    numeric_level = getattr(logging, level.upper(), logging.INFO)
    root = logging.getLogger("cctv_vision")
    root.setLevel(numeric_level)
    root.propagate = False

    formatter = SanitizingFormatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler()
    console_handler.setLevel(numeric_level)
    console_handler.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        log_file, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setLevel(numeric_level)
    file_handler.setFormatter(formatter)

    _MEMORY_HANDLER.setLevel(numeric_level)

    root.addHandler(console_handler)
    root.addHandler(file_handler)
    root.addHandler(_MEMORY_HANDLER)
    _CONFIGURED = True


def get_logger(name: str) -> logging.Logger:
    """Return a namespaced logger under cctv_vision."""
    if not _CONFIGURED:
        setup_logging()
    short_name = name if name.startswith("cctv_vision") else f"cctv_vision.{name}"
    return logging.getLogger(short_name)


def get_recent_logs(limit: int = 50) -> List[LogEntry]:
    """Return recent sanitized log entries for UI display."""
    return _MEMORY_HANDLER.get_entries(limit=limit)


def clear_recent_logs() -> None:
    """Clear the in-memory log buffer."""
    _MEMORY_HANDLER.clear()
