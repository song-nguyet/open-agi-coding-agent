"""Run the execution-graded benchmark with a configured model provider."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from agi_coding_agent.execution import ExecutionRunner, agent_solver, load_execution_tasks
from agi_coding_agent.policy import Policy
from agi_coding_agent.provider import ModelProvider, create_provider_from_env
from agi_coding_agent.runtime import Pricing
from agi_coding_agent.sandbox import docker_sandbox_factory
from agi_coding_agent.trajectory import (
    TrajectoryStore,
    mine_failures,
    records_from_execution_report,
)


def _provider(name: str) -> ModelProvider:
    return create_provider_from_env(name, os.environ)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", type=Path, default=Path("evals/execution"))
    parser.add_argument("--output", type=Path, default=Path("build/execution-report.json"))
    parser.add_argument("--provider", default="none")
    parser.add_argument("--max-steps", type=int, default=8)
    parser.add_argument("--allow-write", action="store_true", help="Grant workspace write tool")
    parser.add_argument("--allow-shell", action="store_true", help="Grant allowlisted shell tool")
    parser.add_argument("--fail-on-failure", action="store_true")
    parser.add_argument("--sandbox-image", default="python:3.11-slim")
    parser.add_argument("--max-context-chars", type=int, default=None)
    parser.add_argument("--max-cost-usd", type=float, default=None)
    parser.add_argument("--price-input-per-million", type=float, default=None)
    parser.add_argument("--price-output-per-million", type=float, default=None)
    parser.add_argument("--trajectory", type=Path, help="Append redacted trajectory metadata JSONL")
    parser.add_argument("--mine-failures", type=Path, help="Write deterministic failure mining report")
    args = parser.parse_args()
    tasks = load_execution_tasks(args.suite)
    if not tasks:
        raise ValueError("execution suite is empty")
    policy = Policy(allow_write=args.allow_write, allow_shell=args.allow_shell)
    pricing = None
    if args.price_input_per_million is not None or args.price_output_per_million is not None:
        if args.price_input_per_million is None or args.price_output_per_million is None:
            raise ValueError("both price input and output per million are required")
        pricing = Pricing(args.price_input_per_million, args.price_output_per_million)
    if args.max_cost_usd is not None and pricing is None:
        raise ValueError("price input/output per million are required when --max-cost-usd is set")
    solver = agent_solver(
        _provider(args.provider),
        policy=policy,
        max_steps=args.max_steps,
        sandbox_factory=docker_sandbox_factory(args.sandbox_image),
        pricing=pricing,
        max_cost_usd=args.max_cost_usd,
        max_context_chars=args.max_context_chars,
    )
    report = ExecutionRunner(docker_sandbox_factory(args.sandbox_image)).run(tasks, solver)
    ExecutionRunner.export(report, args.output)
    if args.trajectory is not None:
        store = TrajectoryStore(args.trajectory)
        existing = {record.record_id for record in store.records()}
        model = os.environ.get("AGI_MODEL_NAME", "").strip() or "unknown"
        for record in records_from_execution_report(report, provider=args.provider, model=model):
            if record.record_id not in existing:
                store.add(record)
                existing.add(record.record_id)
        if args.mine_failures is not None:
            mine_failures(store.records()).write(args.mine_failures)
    print(
        f"mode={report.evaluation_mode} tasks={report.total} "
        f"resolve_rate={(report.resolve_rate or 0.0):.3f} report={args.output}"
    )
    if args.fail_on_failure and report.failed > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
