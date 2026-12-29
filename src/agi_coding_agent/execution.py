"""Execution-graded benchmark runner over isolated fixtures and hidden tests."""

from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol, cast

from .agent import Agent
from .coding_tools import workspace_registry
from .evaluation import EvaluationError
from .models import Task
from .policy import Policy
from .provider import ModelProvider
from .registry import ToolRegistry, ToolSpec
from .sandbox import DockerSandbox, SandboxedWorkspaceTools, SandboxResult
from .tools import WorkspaceTools

MAX_CHECK_OUTPUT_CHARS = 2_000


class SandboxRunner(Protocol):
    def run(self, argv: list[str]) -> SandboxResult:
        ...


Solver = Callable[["ExecutionTask", Path], None]
SandboxFactory = Callable[[Path], SandboxRunner]


class AgentRunError(RuntimeError):
    """Raised when the agent solver does not complete a task."""


class _ToolAwareProvider(Protocol):
    tools: tuple[ToolSpec, ...]


def agent_solver(
    provider: ModelProvider,
    *,
    policy: Policy | None = None,
    max_steps: int = 8,
    max_tokens: int = 4096,
    timeout_seconds: float = 120.0,
    sandbox_factory: SandboxFactory | None = None,
) -> Solver:
    """Build a solver that runs the bounded agent with workspace tools.

    When sandbox_factory is provided, shell tool calls run inside the sandbox
    instead of the host while file read/write stay workspace-scoped.
    """
    active_policy = policy or Policy()

    def solve(task: ExecutionTask, workspace: Path) -> None:
        if sandbox_factory is not None:
            toolset = SandboxedWorkspaceTools(
                workspace, active_policy, sandbox_factory(workspace)
            )
            tools = workspace_registry(toolset)
        else:
            tools = workspace_registry(WorkspaceTools(workspace, active_policy))
        _advertise_tools(provider, tools)
        result = Agent(max_steps, max_tokens, timeout_seconds).run(
            Task(task.prompt, str(workspace), task.task_id),
            provider=provider,
            tools=tools,
            policy=active_policy,
        )
        if result.status != "completed":
            raise AgentRunError("agent did not complete the task")

    return solve


def _advertise_tools(provider: ModelProvider, tools: ToolRegistry) -> None:
    if not hasattr(provider, "tools"):
        return
    try:
        cast(_ToolAwareProvider, provider).tools = tools.specs()
    except (AttributeError, TypeError):
        return


@dataclass(frozen=True)
class ExecutionTask:
    task_id: str
    prompt: str
    fixture: Path
    hidden_tests: tuple[tuple[str, ...], ...]
    hidden_files: Path | None = None

    @classmethod
    def from_dict(cls, payload: dict[str, object], task_dir: Path) -> ExecutionTask:
        task_id = payload.get("task_id")
        prompt = payload.get("prompt")
        raw_tests = payload.get("hidden_tests")
        if not isinstance(task_id, str) or not task_id.strip():
            raise EvaluationError("task_id must be a non-empty string")
        if not isinstance(prompt, str) or not prompt.strip():
            raise EvaluationError("prompt must be a non-empty string")
        if not isinstance(raw_tests, list) or not raw_tests:
            raise EvaluationError("hidden_tests must be a non-empty list")
        tests: list[tuple[str, ...]] = []
        for item in raw_tests:
            if (
                not isinstance(item, list)
                or not item
                or not all(isinstance(part, str) and part for part in item)
            ):
                raise EvaluationError("each hidden test must be a non-empty argv list of strings")
            tests.append(tuple(item))
        fixture = task_dir / "fixture"
        if not fixture.is_dir():
            raise EvaluationError("fixture directory is required")
        hidden_dir = task_dir / "hidden"
        hidden: Path | None = hidden_dir if hidden_dir.is_dir() else None
        return cls(task_id.strip(), prompt, fixture, tuple(tests), hidden)


def load_execution_tasks(directory: Path) -> tuple[ExecutionTask, ...]:
    if not directory.exists() or not directory.is_dir():
        raise EvaluationError("execution task directory does not exist")
    tasks: list[ExecutionTask] = []
    seen: set[str] = set()
    for path in sorted(directory.glob("*/task.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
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


@dataclass(frozen=True)
class ExecutionReport:
    schema_version: int
    evaluation_mode: str
    total: int
    resolved: int
    failed: int
    resolve_rate: float | None
    cases: tuple[ExecutionCase, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "evaluation_mode": self.evaluation_mode,
            "total": self.total,
            "resolved": self.resolved,
            "failed": self.failed,
            "resolve_rate": self.resolve_rate,
            "cases": [asdict(case) for case in self.cases],
        }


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
                try:
                    solver(task, workspace)
                except Exception as exc:  # noqa: BLE001 - isolate solver failure per task
                    failure_code = type(exc).__name__
                checks: list[ExecutionCheck] = []
                if failure_code is None:
                    if task.hidden_files is not None:
                        shutil.copytree(task.hidden_files, workspace, dirs_exist_ok=True)
                    sandbox = self.sandbox_factory(workspace)
                    for index, argv in enumerate(task.hidden_tests, 1):
                        try:
                            result = sandbox.run(list(argv))
                            check = ExecutionCheck(
                                f"hidden-{index}",
                                argv,
                                result.returncode == 0 and not result.timed_out,
                                result.returncode,
                                result.timed_out,
                                result.output[:MAX_CHECK_OUTPUT_CHARS],
                            )
                        except Exception as exc:  # noqa: BLE001 - record sandbox failure
                            failure_code = type(exc).__name__
                            check = ExecutionCheck(f"hidden-{index}", argv, False, None, False, "")
                        checks.append(check)
                resolved = failure_code is None and bool(checks) and all(c.passed for c in checks)
                cases.append(ExecutionCase(task.task_id, resolved, tuple(checks), failure_code))
        resolved_count = sum(case.resolved for case in cases)
        total = len(cases)
        return ExecutionReport(
            schema_version=1,
            evaluation_mode="execution",
            total=total,
            resolved=resolved_count,
            failed=total - resolved_count,
            resolve_rate=resolved_count / total,
            cases=tuple(cases),
        )

    @staticmethod
    def export(report: ExecutionReport, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(report.to_dict(), indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
