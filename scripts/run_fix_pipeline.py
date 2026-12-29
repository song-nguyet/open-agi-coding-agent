"""Run issue -> verified fix -> offline draft PR preview."""

from __future__ import annotations

import argparse
import os
import tempfile
from pathlib import Path

from agi_coding_agent.github_draft import IssueInput
from agi_coding_agent.pipeline import DraftFixPipeline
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
    parser.add_argument("repository")
    parser.add_argument("issue_number", type=int)
    parser.add_argument("title")
    parser.add_argument("head")
    parser.add_argument("--base", default="main")
    parser.add_argument("--body", default="")
    parser.add_argument("--workspace", type=Path, default=Path("."))
    parser.add_argument("--provider", default="none")
    parser.add_argument("--check", action="append", choices=sorted(CHECKS), default=[])
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--output", type=Path, default=Path("build/fix-pipeline-result.json"))
    args = parser.parse_args()
    selected = args.check or ["test"]
    commands = [VerifyCommand(name, CHECKS[name]) for name in selected]
    policy = Policy(allow_write=True, allow_shell=True)
    with tempfile.TemporaryDirectory(prefix="agi-pipeline-checkpoints-") as temporary:
        try:
            pipeline = DraftFixPipeline(
                workspace=args.workspace,
                provider=create_provider_from_env(args.provider, os.environ),
                policy=policy,
                checkpoints_dir=Path(temporary),
                verify_commands=commands,
                issue=IssueInput(args.repository, args.issue_number, args.title, args.body),
                head=args.head,
                base=args.base,
                max_attempts=args.max_attempts,
            )
            result = pipeline.run()
        except ValueError as exc:
            raise SystemExit(f"error: {exc}") from exc
    result.write(args.output)
    fingerprint = result.preview.fingerprint() if result.preview is not None else None
    print(
        f"status={result.status} attempts={len(result.verified.attempts)} "
        f"changed={len(result.changed_files)} preview={fingerprint} report={args.output}"
    )
    return 0 if result.status == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
