"""Deterministic offline benchmark metrics for the planning-smoke mode."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from time import perf_counter_ns
from typing import Any

from .agent import Agent
from .evaluation import EvaluationTask
from .models import AgentResult, Task

PlanCallable = Callable[[Task], AgentResult]
ClockCallable = Callable[[], int]


@dataclass(frozen=True)
class BenchmarkCase:
    task_id: str
    plan_status: str | None
    passed: bool
    latency_ns: int
    failure_code: str | None = None


@dataclass(frozen=True)
class BenchmarkReport:
    schema_version: int
    evaluation_mode: str
    total: int
    passed: int
    failed: int
    pass_rate: float | None
    pass_at_1: float | None
    mean_latency_ns: int | None
    status_counts: dict[str, int]
    failure_counts: dict[str, int]
    cases: tuple[BenchmarkCase, ...]

    def to_dict(self, include_timing: bool = True) -> dict[str, Any]:
        cases = []
        for case in self.cases:
            item = asdict(case)
            if not include_timing:
                item.pop("latency_ns")
            cases.append(item)
        payload: dict[str, Any] = {
            "schema_version": self.schema_version,
            "evaluation_mode": self.evaluation_mode,
            "total": self.total,
            "passed": self.passed,
            "failed": self.failed,
            "pass_rate": self.pass_rate,
            "pass_at_1": self.pass_at_1,
            "status_counts": self.status_counts,
            "failure_counts": self.failure_counts,
            "cases": cases,
        }
        if include_timing:
            payload["mean_latency_ns"] = self.mean_latency_ns
        return payload


class BenchmarkRunner:
    """Run bounded planning without executing acceptance strings or tools."""

    def __init__(
        self,
        agent: Agent | None = None,
        plan: PlanCallable | None = None,
        clock_ns: ClockCallable = perf_counter_ns,
    ) -> None:
        self.agent = agent or Agent()
        self.plan = plan or self.agent.plan
        self.clock_ns = clock_ns

    def run(self, tasks: tuple[EvaluationTask, ...], workspace: Path) -> BenchmarkReport:
        if not tasks:
            raise ValueError("benchmark suite must not be empty")
        task_ids = [item.task_id for item in tasks]
        if len(set(task_ids)) != len(task_ids):
            raise ValueError("benchmark task IDs must be unique")
        cases: list[BenchmarkCase] = []
        for item in sorted(tasks, key=lambda task: task.task_id):
            started = self.clock_ns()
            plan_status: str | None = None
            failure_code: str | None = None
            try:
                result = self.plan(Task(item.prompt, str(workspace), item.task_id))
                plan_status = result.status
            except Exception as exc:  # noqa: BLE001 - isolate one benchmark case failure
                failure_code = type(exc).__name__
            latency_ns = max(0, self.clock_ns() - started)
            case_passed = plan_status == "planned"
            cases.append(BenchmarkCase(item.task_id, plan_status, case_passed, latency_ns, failure_code))

        total = len(cases)
        passed_count = sum(case.passed for case in cases)
        status_counts: dict[str, int] = {}
        failure_counts: dict[str, int] = {}
        for case in cases:
            status = case.plan_status or "failed"
            status_counts[status] = status_counts.get(status, 0) + 1
            if case.failure_code is not None:
                failure_counts[case.failure_code] = failure_counts.get(case.failure_code, 0) + 1
        return BenchmarkReport(
            schema_version=1,
            evaluation_mode="planning_smoke",
            total=total,
            passed=passed_count,
            failed=total - passed_count,
            pass_rate=passed_count / total,
            pass_at_1=passed_count / total,
            mean_latency_ns=sum(case.latency_ns for case in cases) // total,
            status_counts=dict(sorted(status_counts.items())),
            failure_counts=dict(sorted(failure_counts.items())),
            cases=tuple(cases),
        )

    @staticmethod
    def export(report: BenchmarkReport, path: Path, include_timing: bool = True) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = report.to_dict(include_timing=include_timing)
        path.write_text(
            json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
