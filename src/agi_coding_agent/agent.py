"""Bounded orchestration with a safe planning-only default."""

from __future__ import annotations

from dataclasses import dataclass

from .models import AgentResult, Event, Task
from .planner import make_plan


@dataclass
class Agent:
    max_steps: int = 8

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
