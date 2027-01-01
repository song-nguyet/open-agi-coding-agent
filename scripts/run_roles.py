"""Run a bounded provider-backed multi-role workflow over one task."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from agi_coding_agent.multi_agent import SequentialWorkflow
from agi_coding_agent.provider import create_provider_from_env
from agi_coding_agent.roles import ProviderRoleRunner
from agi_coding_agent.runtime import resolve_pricing


def _payload(result) -> dict[str, object]:
    return {
        "task_id": result.task_id,
        "completed": result.completed,
        "reason": result.reason,
        "elapsed_seconds": round(result.elapsed_seconds, 6),
        "roles": [
            {
                "role": role.role,
                "ok": role.ok,
                "output": role.output,
                "elapsed_seconds": round(role.elapsed_seconds, 6),
            }
            for role in result.roles
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("prompt")
    parser.add_argument("--roles", default="architect,coder,reviewer")
    parser.add_argument("--provider", default="none")
    parser.add_argument("--max-steps", type=int, default=2)
    parser.add_argument("--max-tokens", type=int, default=1024)
    parser.add_argument("--timeout-seconds", type=float, default=60.0)
    parser.add_argument("--price-input-per-million", type=float, default=None)
    parser.add_argument("--price-output-per-million", type=float, default=None)
    parser.add_argument("--max-cost-usd", type=float, default=None)
    parser.add_argument("--output", type=Path, default=Path("build/roles-result.json"))
    args = parser.parse_args()
    roles = tuple(part.strip() for part in args.roles.split(",") if part.strip())
    if not roles:
        raise SystemExit("error: at least one role is required")
    try:
        pricing, max_cost_usd = resolve_pricing(
            args.price_input_per_million,
            args.price_output_per_million,
            args.max_cost_usd,
        )
        runner = ProviderRoleRunner(
            create_provider_from_env(args.provider, os.environ),
            max_steps=args.max_steps,
            max_tokens=args.max_tokens,
            timeout_seconds=args.timeout_seconds,
            pricing=pricing,
            max_cost_usd=max_cost_usd,
        )
        result = SequentialWorkflow(roles=roles).run("roles-task", args.prompt, runner)
    except ValueError as exc:
        raise SystemExit(f"error: {exc}") from exc
    payload = _payload(result)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        f"completed={result.completed} reason={result.reason} "
        f"roles={len(result.roles)} report={args.output}"
    )
    return 0 if result.completed else 1


if __name__ == "__main__":
    raise SystemExit(main())
