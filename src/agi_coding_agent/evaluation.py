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
    category: str = "general"
    fixture: str = ""
    budgets: tuple[tuple[str, int], ...] = ()
    known_failures: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, payload: dict[str, object]) -> EvaluationTask:
        task_id = payload.get("task_id")
        prompt = payload.get("prompt")
        acceptance = payload.get("acceptance")
        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("task_id must be a non-empty string")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("prompt must be a non-empty string")
        if not isinstance(acceptance, list) or not all(isinstance(item, str) and item for item in acceptance):
            raise ValueError("acceptance must be a non-empty list of strings")
        risk = payload.get("risk", "low")
        category = payload.get("category", "general")
        fixture = payload.get("fixture", "")
        if not isinstance(risk, str) or not isinstance(category, str) or not isinstance(fixture, str):
            raise TypeError("risk, category, and fixture must be strings")
        raw_budgets = payload.get("budgets", {})
        if not isinstance(raw_budgets, dict) or not all(
            isinstance(key, str) and isinstance(value, int) and value > 0
            for key, value in raw_budgets.items()
        ):
            raise ValueError("budgets must be a map of positive integer values")
        known_failures = payload.get("known_failures", [])
        if not isinstance(known_failures, list) or not all(isinstance(item, str) for item in known_failures):
            raise ValueError("known_failures must be a list of strings")
        return cls(
            task_id.strip(),
            prompt,
            tuple(acceptance),
            risk,
            category,
            fixture,
            tuple(sorted(raw_budgets.items())),
            tuple(known_failures),
        )


def load_tasks(directory: Path) -> tuple[EvaluationTask, ...]:
    if not directory.exists() or not directory.is_dir():
        raise ValueError("evaluation task directory does not exist")
    tasks: list[EvaluationTask] = []
    seen: set[str] = set()
    for path in sorted(directory.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise TypeError(f"{path.name} must contain a JSON object")
        task = EvaluationTask.from_dict(payload)
        if task.task_id in seen:
            raise ValueError(f"duplicate task_id: {task.task_id}")
        seen.add(task.task_id)
        tasks.append(task)
    return tuple(tasks)


def replay_plans(tasks: tuple[EvaluationTask, ...], workspace: Path) -> dict[str, str]:
    agent = Agent()
    results: dict[str, str] = {}
    for item in tasks:
        if item.task_id in results:
            raise ValueError(f"duplicate task_id: {item.task_id}")
        try:
            results[item.task_id] = agent.plan(Task(item.prompt, str(workspace), item.task_id)).status
        except Exception:  # noqa: BLE001 - replay records a stable per-task failure
            results[item.task_id] = "failed"
    return results
