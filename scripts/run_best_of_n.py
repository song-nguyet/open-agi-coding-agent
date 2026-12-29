"""Run an issue-agnostic task with Best-of-N verified samples."""

from __future__ import annotations

import argparse
import os
import tempfile
from pathlib import Path

from agi_coding_agent.best_of_n import BestOfNError, BestOfNRunner
from agi_coding_agent.policy import Policy
from agi_coding_agent.provider import create_provider_from_env
from agi_coding_agent.verified_runner import VerifyCommand

CHECKS: dict[str, tuple[str, ...]] = {
    "test": ("pytest", "-q"),
    "lint": ("ruff", "check", "."),
    "type": ("mypy", "src"),
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("prompt")
    parser.add_argument("--workspace", type=Path, default=Path("."))
    parser.add_argument("--provider", default="none")
    parser.add_argument("--check", action="append", choices=sorted(CHECKS), default=[])
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--max-steps", type=int, default=8)
    parser.add_argument("--output", type=Path, default=Path("build/best-of-n-result.json"))
    args = parser.parse_args()
    selected = args.check or ["test"]
    commands = [VerifyCommand(name, CHECKS[name]) for name in selected]
    policy = Policy(allow_write=True, allow_shell=True)
    with tempfile.TemporaryDirectory(prefix="agi-bestofn-checkpoints-") as temporary:
        try:
            runner = BestOfNRunner(
                workspace=args.workspace,
                provider=create_provider_from_env(args.provider, os.environ),
                policy=policy,
                checkpoints_dir=Path(temporary),
                verify_commands=commands,
                samples=args.samples,
                max_steps=args.max_steps,
            )
            result = runner.run(args.prompt)
        except (BestOfNError, ValueError) as exc:
            raise SystemExit(f"error: {exc}") from exc
    result.write(args.output)
    print(
        f"status={result.status} samples={len(result.samples)} "
        f"selected={result.selected_sample} restored={result.restored} report={args.output}"
    )
    return 0 if result.status == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
