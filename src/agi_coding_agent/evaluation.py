"""Offline benchmark task loading and deterministic replay helpers."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .agent import Agent
from .models import Task


@dataclass(frozen=True)
class EvaluationTask:
    task_id: str
    prompt: str
    acceptance: tuple[str, ...]
    risk: str = "low"

    @classmethod
    def from_dict(cls, payload: dict[str, object]) -> "EvaluationTask":
        task_id = payload.get("task_id")
        prompt = payload.get("prompt")
        acceptance = payload.get("acceptance")
        if not isinstance(task_id, str) or not isinstance(prompt, str) or not isinstance(acceptance, list):
            raise ValueError("task requires string task_id, string prompt, and list acceptance")
        if not all(isinstance(item, str) for item in acceptance):
            raise ValueError("acceptance items must be strings")
        risk = payload.get("risk", "low")
        if not isinstance(risk, str):
            raise ValueError("risk must be a string")
        return cls(task_id, prompt, tuple(acceptance), risk)


def load_tasks(directory: Path) -> tuple[EvaluationTask, ...]:
    tasks: list[EvaluationTask] = []
    for path in sorted(directory.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"{path.name} must contain a JSON object")
        tasks.append(EvaluationTask.from_dict(payload))
    return tuple(tasks)


def replay_plans(tasks: tuple[EvaluationTask, ...], workspace: Path) -> dict[str, str]:
    agent = Agent()
    return {
        item.task_id: agent.plan(Task(item.prompt, str(workspace), item.task_id)).status
        for item in tasks
    }
