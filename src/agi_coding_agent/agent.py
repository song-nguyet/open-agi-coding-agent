"""Bounded orchestration with a safe planning-only default."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from .coding_tools import advertise_tool_specs
from .models import AgentResult, Event, Task
from .policy import Policy
from .registry import ToolRegistry

__all__ = ["Agent", "AgentResult"]
from .planner import make_plan
from .provider import DryRunProvider, ModelProvider
from .runtime import BoundedRuntime, Pricing, RuntimeConfig
from .tracing import EventSink, redact


@dataclass
class Agent:
    max_steps: int = 8
    max_tokens: int = 4096
    timeout_seconds: float = 120.0
    max_context_chars: int | None = None
    pricing: Pricing | None = None
    max_cost_usd: float | None = None

    def __post_init__(self) -> None:
        if (
            self.max_steps < 1
            or self.max_tokens < 1
            or not math.isfinite(self.timeout_seconds)
            or self.timeout_seconds <= 0
        ):
            raise ValueError("agent budgets must be positive and finite")
        if self.max_context_chars is not None and self.max_context_chars < 1:
            raise ValueError("max_context_chars must be positive")

    def plan(self, task: Task) -> AgentResult:
        steps = make_plan(task.prompt, self.max_steps)
        events = (
            Event(
                "task.accepted",
                "Task accepted in planning-only mode",
                metadata={"task_id": task.task_id},
            ),
            Event(
                "plan.created",
                "Bounded plan created",
                metadata={"step_count": len(steps)},
            ),
        )
        return AgentResult(
            task_id=task.task_id,
            status="planned",
            summary="Plan created; no files, shell commands, network calls, or Git actions were performed.",
            steps=steps,
            events=events,
        )

    def run(
        self,
        task: Task,
        provider: ModelProvider | None = None,
        sink: EventSink | None = None,
        tools: ToolRegistry | None = None,
        policy: Policy | None = None,
    ) -> AgentResult:
        """Run provider turns under budgets with optional policy-checked tools."""
        try:
            active_provider = provider or DryRunProvider()
            if tools is not None:
                advertise_tool_specs(active_provider, tools)
            runtime_result = BoundedRuntime(
                RuntimeConfig(
                    self.max_steps,
                    self.max_tokens,
                    self.timeout_seconds,
                    max_cost_usd=self.max_cost_usd,
                    pricing=self.pricing,
                    max_context_chars=self.max_context_chars,
                )
            ).run(task, active_provider, tools=tools, policy=policy)
            events = tuple(runtime_result.state.events)
            if sink is not None:
                for event in events:
                    sink.emit(event)
            status: Literal["completed", "failed"] = (
                "completed" if runtime_result.status == "completed" else "failed"
            )
            return AgentResult(
                task.task_id,
                status,
                redact(runtime_result.response, 8_000),
                events=events,
                step_count=runtime_result.state.step_count,
                tokens_used=runtime_result.state.tokens_used,
                cost_usd=runtime_result.state.cost_usd,
            )
        except Exception as exc:  # noqa: BLE001 - convert provider failures to safe task results
            event = Event(
                "task.failed",
                redact(f"{type(exc).__name__}: {exc}"),
                metadata={"task_id": task.task_id},
            )
            if sink is not None:
                sink.emit(event)
            return AgentResult(task.task_id, "failed", "Task failed within runtime policy.", events=(event,))
