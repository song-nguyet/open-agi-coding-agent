"""Run a verified coding task with bounded retries and checkpoint rollback."""

from __future__ import annotations

import argparse
import os
import tempfile
from pathlib import Path

from agi_coding_agent.policy import Policy
from agi_coding_agent.provider import create_provider_from_env
from agi_coding_agent.verified_runner import (
    VerifiedCodingRunner,
    VerifiedRunError,
    VerifyCommand,
)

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
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--max-steps", type=int, default=8)
    parser.add_argument("--checkpoints-dir", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=Path("build/verified-result.json"))
    args = parser.parse_args()
    selected = args.check or ["test"]
    commands = [VerifyCommand(name, CHECKS[name]) for name in selected]
    policy = Policy(allow_write=True, allow_shell=True)
    try:
        with tempfile.TemporaryDirectory(prefix="agi-checkpoints-") as temporary:
            checkpoints_dir = (
                args.checkpoints_dir
                if args.checkpoints_dir is not None
                else Path(temporary)
            )
            runner = VerifiedCodingRunner(
                workspace=args.workspace,
                provider=create_provider_from_env(args.provider, os.environ),
                policy=policy,
                checkpoints_dir=checkpoints_dir,
                verify_commands=commands,
                max_attempts=args.max_attempts,
                max_steps=args.max_steps,
            )
            result = runner.run(args.prompt)
    except (VerifiedRunError, ValueError) as exc:
        raise SystemExit(f"error: {exc}") from exc
    result.write(args.output)
    print(
        f"status={result.status} attempts={len(result.attempts)} "
        f"restored={result.restored} report={args.output}"
    )
    return 0 if result.status == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
