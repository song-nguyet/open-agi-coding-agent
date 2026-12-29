"""Run one approval-gated improvement cycle over an execution suite."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from agi_coding_agent.execution import agent_solver, load_execution_tasks
from agi_coding_agent.improvement import ImprovementCycle
from agi_coding_agent.policy import Policy
from agi_coding_agent.provider import create_provider_from_env
from agi_coding_agent.sandbox import DockerSandbox
from agi_coding_agent.self_improve import PromotionApproval
from agi_coding_agent.trajectory import TrajectoryStore


def _solver(provider_name: str, model: str | None, policy: Policy):
    env = dict(os.environ)
    if model:
        env["AGI_MODEL_NAME"] = model
    provider = create_provider_from_env(provider_name, env)
    return agent_solver(provider, policy=policy, sandbox_factory=DockerSandbox)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trajectory", type=Path, required=True)
    parser.add_argument("--suite", type=Path, default=Path("evals/execution"))
    parser.add_argument("--baseline-provider", required=True)
    parser.add_argument("--candidate-provider", required=True)
    parser.add_argument("--baseline-model", default=None)
    parser.add_argument("--candidate-model", default=None)
    parser.add_argument("--min-support", type=int, default=2)
    parser.add_argument("--min-delta", type=float, default=0.05)
    parser.add_argument("--require-significance", action="store_true")
    parser.add_argument("--alpha", type=float, default=0.05)
    parser.add_argument("--approval-operator", default=None)
    parser.add_argument("--approval-fingerprint", default=None)
    parser.add_argument("--skills-dir", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=Path("build/improvement-cycle.json"))
    args = parser.parse_args()
    tasks = load_execution_tasks(args.suite)
    if not tasks:
        raise SystemExit("error: execution suite is empty")
    policy = Policy(allow_write=True, allow_shell=True)
    approval = None
    if args.approval_operator is not None or args.approval_fingerprint is not None:
        if not args.approval_operator or not args.approval_fingerprint:
            raise SystemExit("error: approval requires both operator and fingerprint")
        approval = PromotionApproval(args.approval_fingerprint, args.approval_operator)
    cycle = ImprovementCycle(
        TrajectoryStore(args.trajectory),
        tasks,
        min_support=args.min_support,
    )
    try:
        result = cycle.run(
            baseline_solver=_solver(args.baseline_provider, args.baseline_model, policy),
            candidate_solver=_solver(args.candidate_provider, args.candidate_model, policy),
            baseline_id=args.baseline_provider,
            candidate_id=args.candidate_provider,
            experiment_id="improvement-cycle",
            min_delta=args.min_delta,
            require_significance=args.require_significance,
            alpha=args.alpha,
            approval=approval,
            skills_dir=args.skills_dir,
        )
    except ValueError as exc:
        raise SystemExit(f"error: {exc}") from exc
    result.write(args.output)
    print(
        f"status={result.status} reason={result.reason} "
        f"fingerprint={result.fingerprint} promoted={result.promoted_path} report={args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
