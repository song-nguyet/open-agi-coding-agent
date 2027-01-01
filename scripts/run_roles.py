"""Run a bounded provider-backed multi-role workflow over one task."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from agi_coding_agent.context import ContextAssembler, format_context_warnings
from agi_coding_agent.imports import ImportGraph
from agi_coding_agent.index import RepositoryIndex
from agi_coding_agent.memory import MemoryStore
from agi_coding_agent.multi_agent import SequentialWorkflow, compare_runs
from agi_coding_agent.policy import Policy
from agi_coding_agent.provider import create_provider_from_env
from agi_coding_agent.roles import ProviderRoleRunner
from agi_coding_agent.runtime import resolve_pricing
from agi_coding_agent.skills import SkillCatalog
from agi_coding_agent.symbols import SymbolIndex
from agi_coding_agent.tracing import JsonlTraceSink


def _payload(result, role_metrics=None) -> dict[str, object]:
    metrics = role_metrics or {}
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
                "steps": metrics.get(role.role, (0, 0, 0.0))[0],
                "tokens_used": metrics.get(role.role, (0, 0, 0.0))[1],
                "cost_usd": metrics.get(role.role, (0, 0, 0.0))[2],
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
    parser.add_argument("--max-total-cost-usd", type=float, default=None)
    parser.add_argument("--workspace", type=Path, default=Path("."))
    parser.add_argument("--memory-file", type=Path, default=None)
    parser.add_argument("--skills-dir", type=Path, default=None)
    parser.add_argument("--index-file", type=Path, default=None)
    parser.add_argument("--build-index", action="store_true")
    parser.add_argument("--symbols", action="store_true")
    parser.add_argument("--imports", action="store_true")
    parser.add_argument("--scan-injection", action="store_true")
    parser.add_argument("--scan-secrets", action="store_true")
    parser.add_argument("--deny-path", action="append", default=[], help="Relative workspace path pattern to exclude")
    parser.add_argument("--trace", type=Path, default=None)
    parser.add_argument("--compare-single", action="store_true")
    parser.add_argument("--single-role", default=None)
    parser.add_argument("--acceptance", action="append", default=[])
    parser.add_argument("--output", type=Path, default=Path("build/roles-result.json"))
    args = parser.parse_args()
    roles = tuple(part.strip() for part in args.roles.split(",") if part.strip())
    if not roles:
        raise SystemExit("error: at least one role is required")
    try:
        role_metrics: dict[str, tuple[int, int, float]] = {}

        def collect_metrics(role: str, steps: int, tokens_used: int, cost_usd: float) -> None:
            role_metrics[role] = (steps, tokens_used, cost_usd)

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
            max_total_cost_usd=args.max_total_cost_usd,
            sink=JsonlTraceSink(args.trace) if args.trace is not None else None,
            metrics_callback=collect_metrics,
        )
        denied_patterns = tuple(raw.strip() for raw in args.deny_path)
        if denied_patterns:
            Policy(denied_paths=denied_patterns)
        memory_store = MemoryStore(args.memory_file) if args.memory_file is not None else None
        skill_catalog = SkillCatalog(args.skills_dir) if args.skills_dir is not None else None
        repository_index = None
        if args.index_file is not None:
            repository_index = RepositoryIndex.load(args.index_file)
        elif args.build_index:
            repository_index = RepositoryIndex.build(
                args.workspace, denied_paths=denied_patterns
            )
        symbol_index = (
            SymbolIndex.build(args.workspace, denied_paths=denied_patterns)
            if args.symbols
            else None
        )
        import_graph = (
            ImportGraph.build(args.workspace, denied_paths=denied_patterns)
            if args.imports
            else None
        )
        prompt_text = args.prompt
        if (
            memory_store is not None
            or skill_catalog is not None
            or repository_index is not None
            or symbol_index is not None
            or import_graph is not None
            or args.scan_injection
            or args.scan_secrets
        ):
            packet = ContextAssembler(
                memory_store=memory_store,
                skill_catalog=skill_catalog,
                repository_index=repository_index,
                symbol_index=symbol_index,
                import_graph=import_graph,
                scan_for_injection=args.scan_injection,
                scan_for_secrets=args.scan_secrets,
                denied_paths=denied_patterns,
            ).build(args.prompt, args.workspace)
            for warning in format_context_warnings(packet):
                print(warning, file=sys.stderr)
            if packet.text:
                prompt_text = f"{args.prompt}\n\n{packet.text}"
        result = SequentialWorkflow(roles=roles).run("roles-task", prompt_text, runner)
        comparison = None
        if args.compare_single:
            single_role = args.single_role or roles[0]
            single_result = SequentialWorkflow(roles=(single_role,)).run(
                "roles-task-single", prompt_text, runner
            )
            comparison = compare_runs(
                single_result,
                result,
                tuple(args.acceptance),
            )
    except ValueError as exc:
        raise SystemExit(f"error: {exc}") from exc
    payload = _payload(result, role_metrics)
    if args.compare_single:
        payload["comparison"] = comparison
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
