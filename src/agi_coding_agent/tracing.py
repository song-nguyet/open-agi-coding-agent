"""Bounded, redactable trace sinks for offline debugging."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Protocol

from .models import Event
from .secrets import redact_secrets

_SECRET_KEY_PATTERN = re.compile(r"(?i)(api[_-]?key|token|secret|password|authorization)")
MAX_TRACE_BYTES = 5_000_000


class TraceError(ValueError):
    """Raised when a trace log cannot be read safely."""


def redact(value: object, limit: int = 4096) -> str:
    return redact_secrets(str(value), limit)


class EventSink(Protocol):
    def emit(self, event: Event) -> None:
        ...


class MemorySink:
    def __init__(self) -> None:
        self.events: list[Event] = []

    def emit(self, event: Event) -> None:
        self.events.append(
            Event(
                event.event_type,
                redact(event.message),
                event.timestamp,
                {
                    str(key): "[REDACTED]" if _SECRET_KEY_PATTERN.search(str(key)) else redact(value)
                    for key, value in event.metadata.items()
                },
            )
        )


class JsonlTraceSink:
    def __init__(self, path: Path) -> None:
        self.path = path
        if self.path.is_symlink():
            raise TraceError("trace path must not be a symlink")
        if self.path.exists() and not self.path.is_file():
            raise TraceError("trace path must be a regular file")
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def emit(self, event: Event) -> None:
        if self.path.is_symlink():
            raise TraceError("trace path must not be a symlink")
        safe = _safe_event(event)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(safe.to_dict(), sort_keys=True) + "\n")


def _safe_event(event: Event) -> Event:
    return Event(
        event.event_type,
        redact(event.message),
        event.timestamp,
        {
            str(key): "[REDACTED]" if _SECRET_KEY_PATTERN.search(str(key)) else redact(value)
            for key, value in event.metadata.items()
        },
    )


def load_trace(path: Path, limit: int = 1000) -> tuple[Event, ...]:
    if limit < 1:
        raise TraceError("trace limit must be positive")
    if path.is_symlink() or not path.is_file():
        raise TraceError("trace path must be a regular file")
    try:
        if path.stat().st_size > MAX_TRACE_BYTES:
            raise TraceError("trace log exceeds size limit")
        lines = path.read_text(encoding="utf-8").splitlines()
    except TraceError:
        raise
    except (OSError, UnicodeDecodeError) as exc:
        raise TraceError("cannot read trace log") from exc
    events: list[Event] = []
    for line in lines:
        if not line.strip():
            continue
        if len(events) >= limit:
            raise TraceError("trace log exceeds the event limit")
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            raise TraceError("trace log contains invalid JSON") from exc
        if not isinstance(payload, dict):
            raise TraceError("trace entries must be JSON objects")
        event_type = payload.get("event_type")
        message = payload.get("message")
        timestamp = payload.get("timestamp")
        raw_metadata = payload.get("metadata", {})
        if (
            not isinstance(event_type, str)
            or not event_type
            or not isinstance(message, str)
            or not isinstance(timestamp, str)
            or not isinstance(raw_metadata, dict)
        ):
            raise TraceError("trace entry has an invalid schema")
        events.append(
            _safe_event(Event(event_type, message, timestamp, dict(raw_metadata)))
        )
    return tuple(events)


def render_trace(events: tuple[Event, ...]) -> str:
    lines: list[str] = []
    for event in events:
        line = f"{event.timestamp} {event.event_type}: {event.message}"
        if event.metadata:
            metadata = " ".join(
                f"{key}={value}" for key, value in sorted(event.metadata.items())
            )
            line = f"{line} [{metadata}]"
        lines.append(line)
    return "\n".join(lines)
