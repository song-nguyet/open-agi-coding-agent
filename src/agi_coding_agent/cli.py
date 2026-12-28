"""Offline-safe command-line interface."""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .agent import Agent
from .config import ConfigurationError, Settings
from .models import Task


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agi-coding-agent", description="Plan coding tasks safely.")
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    plan = subparsers.add_parser("plan", help="Create a deterministic, planning-only task plan")
    plan.add_argument("prompt", help="Coding task to plan")
    plan.add_argument("--workspace", default=None, help="Approved workspace path (default: AGI_WORKSPACE)")
    plan.add_argument("--json", action="store_true", help="Emit structured JSON")
    run = subparsers.add_parser("run", help="Run the offline bounded runtime")
    run.add_argument("prompt", help="Coding task to run")
    run.add_argument("--workspace", default=None, help="Approved workspace path (default: AGI_WORKSPACE)")
    run.add_argument("--json", action="store_true", help="Emit structured JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        settings = Settings.from_env()
        workspace = args.workspace or str(settings.workspace)
        if args.command == "plan":
            result = Agent(max_steps=settings.max_steps).plan(
                Task(prompt=args.prompt, workspace=workspace)
            )
            if args.json:
                print(json.dumps(result.to_dict(), indent=2, sort_keys=True))
            else:
                print(result.summary)
                for step in result.steps:
                    print(f"{step.step_id}: {step.title}")
            return 0
        if args.command == "run":
            result = Agent(
                max_steps=settings.max_steps,
                timeout_seconds=settings.timeout_seconds,
            ).run(Task(prompt=args.prompt, workspace=workspace))
            if args.json:
                print(json.dumps(result.to_dict(), indent=2, sort_keys=True))
            else:
                print(result.summary)
            return 0 if result.status == "completed" else 1
        parser.error("unknown command")
    except (ConfigurationError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
