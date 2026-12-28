"""Provider-neutral model interface with deterministic offline implementation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from .models import Task


@dataclass(frozen=True)
class ProviderResponse:
    """A bounded provider response; providers must report usage explicitly."""

    text: str
    tokens_used: int = 0
    done: bool = True


class ModelProvider(Protocol):
    """Minimal interface required by the runtime."""

    def complete(self, task: Task, context: str) -> ProviderResponse:
        ...


@dataclass(frozen=True)
class DryRunProvider:
    """Offline provider used by tests and the default CLI path."""

    def complete(self, task: Task, context: str) -> ProviderResponse:
        del context
        return ProviderResponse(
            text=f"Planning response for task: {task.prompt}",
            tokens_used=max(1, len(task.prompt.split())),
            done=True,
        )
