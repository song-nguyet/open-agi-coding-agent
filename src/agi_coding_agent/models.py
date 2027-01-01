"""Typed, provider-neutral runtime models."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class Task:
    """A user request with an explicit workspace boundary."""

    prompt: str
    workspace: str
    task_id: str = "local-task"

    def to_dict(self) -> dict[str, str]:
        """Return the task fields as a JSON-serializable dictionary."""
        return {"prompt": self.prompt, "workspace": self.workspace, "task_id": self.task_id}


@dataclass(frozen=True)
class PlanStep:
    """An inspectable, non-executable plan step."""

    step_id: str
    title: str
    kind: Literal["inspect", "edit", "test", "review"] = "inspect"


@dataclass(frozen=True)
class Event:
    """Safe audit event; payloads must never contain secrets."""

    event_type: str
    message: str
    timestamp: str = field(default_factory=utc_now)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AgentResult:
    """Stable result returned by the bounded agent loop."""

    task_id: str
    status: Literal["planned", "completed", "failed"]
    summary: str
    steps: tuple[PlanStep, ...] = ()
    events: tuple[Event, ...] = ()
    step_count: int = 0
    tokens_used: int = 0
    cost_usd: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "status": self.status,
            "summary": self.summary,
            "steps": [asdict(step) for step in self.steps],
            "events": [event.to_dict() for event in self.events],
            "step_count": self.step_count,
            "tokens_used": self.tokens_used,
            "cost_usd": self.cost_usd,
        }
