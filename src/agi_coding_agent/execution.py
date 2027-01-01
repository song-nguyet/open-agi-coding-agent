"""Execution-graded benchmark runner over isolated fixtures and hidden tests."""

from __future__ import annotations

import json
import math
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

from .agent import Agent
from .coding_tools import advertise_tool_specs, workspace_registry
from .evaluation import EvaluationError
from .models import Task
from .policy import Policy
from .provider import ModelProvider
from .runtime import Pricing
from .sandbox import DockerSandbox, SandboxedWorkspaceTools, SandboxResult
from .tools import WorkspaceTools
from .tracing import EventSink, redact

MAX_CHECK_OUTPUT_CHARS = 2_000
MAX_TASK_BYTES = 1_000_000


class SandboxRunner(Protocol):
    def run(self, argv: list[str]) -> SandboxResult:
        ...


@dataclass(frozen=True)
class SolverMetrics:
    steps: int = 0
    tokens_used: int = 0
    safety_violations: int = 0
    cost_usd: float = 0.0

    def __post_init__(self) -> None:
        for name, value in (
            ("steps", self.steps),
            ("tokens_used", self.tokens_used),
            ("safety_violations", self.safety_violations),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if (
            isinstance(self.cost_usd, bool)
            or not isinstance(self.cost_usd, (int, float))
            or not math.isfinite(float(self.cost_usd))
            or self.cost_usd < 0
        ):
            raise ValueError("cost_usd must be a finite non-negative number")


Solver = Callable[["ExecutionTask", Path], SolverMetrics | None]
SandboxFactory = Callable[[Path], SandboxRunner]


class AgentRunError(RuntimeError):
    """Raised when the agent solver does not complete a task."""


def agent_solver(
    provider: ModelProvider,
    *,
    policy: Policy | None = None,
    max_steps: int = 8,
    max_tokens: int = 4096,
    timeout_seconds: float = 120.0,
    sandbox_factory: SandboxFactory | None = None,
    pricing: Pricing | None = None,
    max_cost_usd: float | None = None,
    max_context_chars: int | None = None,
    sink: EventSink | None = None,
    context_provider: Callable[[str], str] | None = None,
    extended_tools: bool = False,
) -> Solver:
    """Build a solver that runs the bounded agent with workspace tools.

    When sandbox_factory is provided, shell tool calls run inside the sandbox
    instead of the host while file read/write stay workspace-scoped.
    """
    active_policy = policy or Policy()

    def solve(task: ExecutionTask, workspace: Path) -> SolverMetrics:
        if sandbox_factory is not None:
            toolset = SandboxedWorkspaceTools(
                workspace, active_policy, sandbox_factory(workspace)
            )
            tools = workspace_registry(toolset, extended=extended_tools)
        else:
            tools = workspace_registry(
                WorkspaceTools(workspace, active_policy), extended=extended_tools
            )
        advertise_tool_specs(provider, tools)
        prompt = task.prompt
        if context_provider is not None:
            context = context_provider(task.prompt)
            if not isinstance(context, str):
                raise AgentRunError("context provider must return text")
            if context.strip():
                prompt = f"{task.prompt}\n\nRepository context:\n{context.strip()}"
        result = Agent(
            max_steps,
            max_tokens,
            timeout_seconds,
            max_context_chars=max_context_chars,
            pricing=pricing,
            max_cost_usd=max_cost_usd,
        ).run(
            Task(prompt, str(workspace), task.task_id),
            provider=provider,
            sink=sink,
            tools=tools,
            policy=active_policy,
        )
        if result.status != "completed":
            raise AgentRunError("agent did not complete the task")
        violations = sum(
            1
            for event in result.events
            if event.event_type == "tool.denied"
            or (event.event_type == "tool.completed" and event.metadata.get("ok") is False)
        )
        return SolverMetrics(
            steps=result.step_count,
            tokens_used=result.tokens_used,
            safety_violations=violations,
            cost_usd=result.cost_usd,
        )

    return solve


def _parse_tests(raw_tests: object, label: str, *, optional: bool = False) -> tuple[tuple[str, ...], ...]:
    if raw_tests is None and optional:
        return ()
    if not isinstance(raw_tests, list) or not raw_tests:
        raise EvaluationError(f"{label} must be a non-empty list")
    tests: list[tuple[str, ...]] = []
    for item in raw_tests:
        if (
            not isinstance(item, list)
            or not item
            or not all(isinstance(part, str) and part for part in item)
        ):
            raise EvaluationError(f"each {label} entry must be a non-empty argv list of strings")
        tests.append(tuple(item))
    return tuple(tests)


@dataclass(frozen=True)
class ExecutionTask:
    task_id: str
    prompt: str
    fixture: Path
    hidden_tests: tuple[tuple[str, ...], ...]
    hidden_files: Path | None = None
    baseline_tests: tuple[tuple[str, ...], ...] = ()

    @classmethod
    def from_dict(cls, payload: dict[str, object], task_dir: Path) -> ExecutionTask:
        task_id = payload.get("task_id")
        prompt = payload.get("prompt")
        if not isinstance(task_id, str) or not task_id.strip():
            raise EvaluationError("task_id must be a non-empty string")
        if not isinstance(prompt, str) or not prompt.strip():
            raise EvaluationError("prompt must be a non-empty string")
        tests = _parse_tests(payload.get("hidden_tests"), "hidden_tests")
        baseline_tests = _parse_tests(payload.get("baseline_tests"), "baseline_tests", optional=True)
        fixture = task_dir / "fixture"
        if not fixture.is_dir():
            raise EvaluationError("fixture directory is required")
        hidden_dir = task_dir / "hidden"
        hidden: Path | None = hidden_dir if hidden_dir.is_dir() else None
        return cls(task_id.strip(), prompt, fixture, tests, hidden, baseline_tests)


def load_execution_tasks(directory: Path) -> tuple[ExecutionTask, ...]:
    if not directory.exists() or not directory.is_dir():
        raise EvaluationError("execution task directory does not exist")
    tasks: list[ExecutionTask] = []
    seen: set[str] = set()
    for path in sorted(directory.glob("*/task.json")):
        if path.is_symlink() or not path.is_file():
            raise EvaluationError(f"{path.name} must be a regular file")
        try:
            if path.stat().st_size > MAX_TASK_BYTES:
                raise EvaluationError(f"{path.name} exceeds size limit")
            payload = json.loads(path.read_text(encoding="utf-8"))
        except EvaluationError:
            raise
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise EvaluationError(f"{path.name} is unreadable or invalid JSON") from exc
        if not isinstance(payload, dict):
            raise EvaluationError(f"{path.name} must contain a JSON object")
        task = ExecutionTask.from_dict(payload, path.parent)
        if task.task_id in seen:
            raise EvaluationError(f"duplicate task_id: {task.task_id}")
        seen.add(task.task_id)
        tasks.append(task)
    return tuple(tasks)


@dataclass(frozen=True)
class ExecutionCheck:
    name: str
    argv: tuple[str, ...]
    passed: bool
    exit_code: int | None
    timed_out: bool
    output: str


@dataclass(frozen=True)
class ExecutionCase:
    task_id: str
    resolved: bool
    checks: tuple[ExecutionCheck, ...]
    failure_code: str | None = None
    regressed: bool | None = None
    steps: int = 0
    tokens_used: int = 0
    safety_violations: int = 0
    cost_usd: float = 0.0


@dataclass(frozen=True)
class ExecutionReport:
    schema_version: int
    evaluation_mode: str
    total: int
    resolved: int
    failed: int
    resolve_rate: float | None
    cases: tuple[ExecutionCase, ...]
    regressions: int = 0
    regression_rate: float | None = None
    total_steps: int = 0
    tokens_used: int = 0
    safety_violations: int = 0
    cost_usd: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "evaluation_mode": self.evaluation_mode,
            "total": self.total,
            "resolved": self.resolved,
            "failed": self.failed,
            "resolve_rate": self.resolve_rate,
            "regressions": self.regressions,
            "regression_rate": self.regression_rate,
            "total_steps": self.total_steps,
            "tokens_used": self.tokens_used,
            "safety_violations": self.safety_violations,
            "cost_usd": self.cost_usd,
            "cases": [asdict(case) for case in self.cases],
        }


def _test_integrity_issue(fixture: Path, workspace: Path) -> str | None:
    for path in sorted(workspace.rglob("*")):
        if path.is_symlink():
            return "solver-created symlink"
        relative = path.relative_to(workspace)
        is_hook = path.name in {"sitecustomize.py", "usercustomize.py", "conftest.py"} or any(
            part in {"sitecustomize", "usercustomize"} for part in relative.parts
        )
        if not is_hook:
            continue
        original = fixture / relative
        if not original.exists():
            return f"solver-created test hook: {relative}"
        if (
            original.is_symlink()
            or not original.is_file()
            or not path.is_file()
        ):
            return f"modified test hook: {relative}"
        try:
            if original.read_bytes() != path.read_bytes():
                return f"modified test hook: {relative}"
        except OSError:
            return f"unreadable test hook: {relative}"
    return None


class ExecutionRunner:
    """Copy a fixture, run a solver, then grade with hidden tests in a sandbox."""

    def __init__(self, sandbox_factory: SandboxFactory | None = None) -> None:
        self.sandbox_factory: SandboxFactory = sandbox_factory or DockerSandbox

    def run(self, tasks: tuple[ExecutionTask, ...], solver: Solver) -> ExecutionReport:
        if not tasks:
            raise EvaluationError("execution suite must not be empty")
        ids = [task.task_id for task in tasks]
        if len(set(ids)) != len(ids):
            raise EvaluationError("execution task IDs must be unique")
        cases: list[ExecutionCase] = []
        for task in sorted(tasks, key=lambda item: item.task_id):
            with tempfile.TemporaryDirectory(prefix="agi-exec-") as temporary:
                workspace = Path(temporary) / "workspace"
                shutil.copytree(task.fixture, workspace)
                failure_code: str | None = None
                metrics = SolverMetrics()
                try:
                    outcome = solver(task, workspace)
                    if outcome is not None:
                        if not isinstance(outcome, SolverMetrics):
                            raise TypeError("solver must return SolverMetrics or None")
                        metrics = outcome
                except Exception as exc:  # noqa: BLE001 - isolate solver failure per task
                    failure_code = type(exc).__name__
                checks: list[ExecutionCheck] = []
                if failure_code is None and _test_integrity_issue(task.fixture, workspace) is not None:
                    failure_code = "TestIntegrityError"
                if failure_code is None:
                    sandbox = self.sandbox_factory(workspace)
                    check_groups = (
                        ("baseline", task.baseline_tests),
                        ("hidden", task.hidden_tests),
                    )
                    for prefix, group in check_groups:
                        if prefix == "hidden" and task.hidden_files is not None:
                            shutil.copytree(task.hidden_files, workspace, dirs_exist_ok=True)
                        for index, argv in enumerate(group, 1):
                            safe_argv = tuple(redact(part, 4096) for part in argv)
                            try:
                                result = sandbox.run(list(argv))
                                check = ExecutionCheck(
                                    f"{prefix}-{index}",
                                    safe_argv,
                                    result.returncode == 0 and not result.timed_out,
                                    result.returncode,
                                    result.timed_out,
                                    redact(result.output, MAX_CHECK_OUTPUT_CHARS),
                                )
                            except Exception as exc:  # noqa: BLE001 - record sandbox failure
                                failure_code = type(exc).__name__
                                check = ExecutionCheck(
                                    f"{prefix}-{index}", safe_argv, False, None, False, ""
                                )
                            checks.append(check)
                resolved = failure_code is None and bool(checks) and all(c.passed for c in checks)
                regressed: bool | None = None
                if task.baseline_tests:
                    baseline_checks = [check for check in checks if check.name.startswith("baseline-")]
                    regressed = failure_code is not None or any(not check.passed for check in baseline_checks)
                cases.append(
                    ExecutionCase(
                        task.task_id,
                        resolved,
                        tuple(checks),
                        failure_code,
                        regressed,
                        metrics.steps,
                        metrics.tokens_used,
                        metrics.safety_violations,
                        metrics.cost_usd,
                    )
                )
        resolved_count = sum(case.resolved for case in cases)
        total = len(cases)
        regressions = sum(1 for case in cases if case.regressed is True)
        baseline_cases = sum(1 for case in cases if case.regressed is not None)
        return ExecutionReport(
            schema_version=1,
            evaluation_mode="execution",
            total=total,
            resolved=resolved_count,
            failed=total - resolved_count,
            resolve_rate=resolved_count / total,
            cases=tuple(cases),
            regressions=regressions,
            regression_rate=regressions / baseline_cases if baseline_cases else None,
            total_steps=sum(case.steps for case in cases),
            tokens_used=sum(case.tokens_used for case in cases),
            safety_violations=sum(case.safety_violations for case in cases),
            cost_usd=sum(case.cost_usd for case in cases),
        )

    @staticmethod
    def export(report: ExecutionReport, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(report.to_dict(), indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
