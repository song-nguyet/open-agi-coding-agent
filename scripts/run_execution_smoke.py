"""End-to-end execution-grading smoke test using reference solution patches."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from agi_coding_agent.execution import (
    ExecutionReport,
    ExecutionRunner,
    SandboxFactory,
    load_execution_tasks,
)
from agi_coding_agent.patch import apply_unified_patch
from agi_coding_agent.policy import Policy
from agi_coding_agent.sandbox import docker_sandbox_factory


def run_suite(suite: Path, sandbox_factory: SandboxFactory | None = None) -> ExecutionReport:
    tasks = load_execution_tasks(suite)
    if not tasks:
        raise ValueError("execution smoke suite is empty")
    solutions: dict[str, str] = {}
    for task in tasks:
        patch_path = task.fixture.parent / "solution.patch"
        if not patch_path.is_file():
            raise ValueError(f"missing solution.patch for {task.task_id}")
        solutions[task.task_id] = patch_path.read_text(encoding="utf-8")
    policy = Policy(allow_write=True)

    def solve(task, workspace: Path):
        apply_unified_patch(workspace, solutions[task.task_id], policy)

    return ExecutionRunner(sandbox_factory).run(tasks, solve)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", type=Path, default=Path("evals/execution"))
    parser.add_argument("--output", type=Path, default=Path("build/execution-smoke-report.json"))
    parser.add_argument("--fail-on-failure", action="store_true")
    parser.add_argument("--sandbox-image", default="python:3.11-slim")
    args = parser.parse_args()
    try:
        factory = docker_sandbox_factory(args.sandbox_image)
        if args.sandbox_image.strip() == "python:3.11-slim":
            report = run_suite(args.suite)
        else:
            report = run_suite(args.suite, factory)
    except ValueError as exc:
        raise SystemExit(f"error: {exc}") from exc
    ExecutionRunner.export(report, args.output)
    print(
        json.dumps(
            {
                "suite": str(args.suite),
                "total": report.total,
                "resolved": report.resolved,
                "regressions": report.regressions,
                "report": str(args.output),
            },
            sort_keys=True,
        )
    )
    if args.fail_on_failure and report.failed > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
