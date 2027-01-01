"""Measured role-based orchestration with isolated, injected agent functions."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from threading import Event
from time import monotonic


@dataclass(frozen=True)
class RoleResult:
    role: str
    output: str
    elapsed_seconds: float
    ok: bool = True


@dataclass(frozen=True)
class WorkflowResult:
    task_id: str
    roles: tuple[RoleResult, ...]
    elapsed_seconds: float
    completed: bool
    reason: str = "completed"


@dataclass(frozen=True)
class WorkflowBudget:
    max_roles: int = 8
    max_output_chars: int = 16_000
    timeout_seconds: float = 120.0

    def __post_init__(self) -> None:
        if (
            self.max_roles < 1
            or self.max_output_chars < 1
            or not math.isfinite(self.timeout_seconds)
            or self.timeout_seconds <= 0
        ):
            raise ValueError("workflow budgets must be positive and finite")


RoleRunner = Callable[[str, str], str]


class SequentialWorkflow:
    """A deterministic role chain; no implicit agents, tools, or network."""

    def __init__(
        self,
        roles: tuple[str, ...] = ("architect", "coder", "tester", "reviewer"),
        max_roles: int = 8,
        budget: WorkflowBudget | None = None,
    ) -> None:
        self.budget = budget or WorkflowBudget(max_roles=max_roles)
        if not roles or len(roles) > self.budget.max_roles or any(not role.strip() for role in roles):
            raise ValueError("workflow roles must be non-empty and within max_roles")
        self.roles = roles

    def run(
        self,
        task_id: str,
        prompt: str,
        runner: RoleRunner,
        cancel_event: Event | None = None,
    ) -> WorkflowResult:
        if not prompt.strip():
            raise ValueError("prompt must not be empty")
        started = monotonic()
        previous = prompt[: self.budget.max_output_chars]
        results: list[RoleResult] = []
        cancel_event = cancel_event or Event()
        for role in self.roles:
            if cancel_event.is_set():
                return WorkflowResult(task_id, tuple(results), monotonic() - started, False, "cancelled")
            if monotonic() - started >= self.budget.timeout_seconds:
                return WorkflowResult(task_id, tuple(results), monotonic() - started, False, "timeout")
            role_started = monotonic()
            try:
                output = runner(role, previous)
                if not isinstance(output, str):
                    raise TypeError("role output must be text")
            except Exception as exc:  # noqa: BLE001 - isolate role failure and redact details
                results.append(RoleResult(role, f"failed: {type(exc).__name__}", monotonic() - role_started, False))
                return WorkflowResult(task_id, tuple(results), monotonic() - started, False, "role_failure")
            previous = output[: self.budget.max_output_chars]
            results.append(RoleResult(role, previous, monotonic() - role_started))
        return WorkflowResult(task_id, tuple(results), monotonic() - started, True, "completed")


def acceptance_coverage(output: str, acceptance_checks: tuple[str, ...]) -> float:
    """Measure literal acceptance-check coverage; this is not semantic grading."""
    if not acceptance_checks:
        return 0.0
    lowered = output.casefold()
    matched = sum(1 for check in acceptance_checks if check.casefold() in lowered)
    return matched / len(acceptance_checks)


def compare_runs(
    single: WorkflowResult,
    multi: WorkflowResult,
    acceptance_checks: tuple[str, ...] = (),
) -> dict[str, float | bool]:
    """Report measured tradeoffs without claiming more roles improve quality."""
    single_output = single.roles[-1].output if single.roles else ""
    multi_output = multi.roles[-1].output if multi.roles else ""
    return {
        "single_completed": single.completed,
        "multi_completed": multi.completed,
        "single_latency_seconds": single.elapsed_seconds,
        "multi_latency_seconds": multi.elapsed_seconds,
        "single_acceptance_coverage": acceptance_coverage(single_output, acceptance_checks),
        "multi_acceptance_coverage": acceptance_coverage(multi_output, acceptance_checks),
        "acceptance_checks_are_literal": True,
        "multi_role_count": float(len(multi.roles)),
    }
