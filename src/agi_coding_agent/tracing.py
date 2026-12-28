"""Bounded, redactable trace sinks for offline debugging."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Protocol

from .models import Event


_SECRET_PATTERN = re.compile(r"(?i)(api[_-]?key|token|secret|password|authorization)(\s*[=:]\s*)([^\s,;]+)")
_SECRET_KEY_PATTERN = re.compile(r"(?i)(api[_-]?key|token|secret|password|authorization)")


def redact(value: object, limit: int = 4096) -> str:
    text = str(value)
    text = _SECRET_PATTERN.sub(r"\1\2[REDACTED]", text)
    return text[:limit]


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
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def emit(self, event: Event) -> None:
        safe = Event(
            event.event_type,
            redact(event.message),
            event.timestamp,
            {
                str(key): "[REDACTED]" if _SECRET_KEY_PATTERN.search(str(key)) else redact(value)
                for key, value in event.metadata.items()
            },
        )
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(safe.to_dict(), sort_keys=True) + "\n")
