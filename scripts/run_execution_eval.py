"""Run the execution-graded benchmark with a configured model provider."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from agi_coding_agent.execution import ExecutionRunner, agent_solver, load_execution_tasks
from agi_coding_agent.policy import Policy
from agi_coding_agent.provider import DryRunProvider, ModelProvider, OpenAICompatibleProvider


def _provider(name: str) -> ModelProvider:
    if name in {"none", "dry-run"}:
        return DryRunProvider()
    if name == "openai-compatible":
        return OpenAICompatibleProvider(
            os.environ.get("AGI_MODEL_BASE_URL", ""),
            os.environ.get("AGI_MODEL_NAME", ""),
            os.environ.get("AGI_MODEL_API_KEY", ""),
        )
    raise ValueError(f"unsupported provider: {name}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", type=Path, default=Path("evals/execution"))
    parser.add_argument("--output", type=Path, default=Path("build/execution-report.json"))
    parser.add_argument("--provider", default="none")
    parser.add_argument("--max-steps", type=int, default=8)
    parser.add_argument("--allow-write", action="store_true", help="Grant workspace write tool")
    parser.add_argument("--allow-shell", action="store_true", help="Grant allowlisted shell tool")
    parser.add_argument("--fail-on-failure", action="store_true")
    args = parser.parse_args()
    tasks = load_execution_tasks(args.suite)
    if not tasks:
        raise ValueError("execution suite is empty")
    policy = Policy(allow_write=args.allow_write, allow_shell=args.allow_shell)
    solver = agent_solver(_provider(args.provider), policy=policy, max_steps=args.max_steps)
    report = ExecutionRunner().run(tasks, solver)
    ExecutionRunner.export(report, args.output)
    print(
        f"mode={report.evaluation_mode} tasks={report.total} "
        f"resolve_rate={(report.resolve_rate or 0.0):.3f} report={args.output}"
    )
    if args.fail_on_failure and report.failed > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
