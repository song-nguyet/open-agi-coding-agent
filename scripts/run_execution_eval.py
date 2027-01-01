"""Run the execution-graded benchmark with a configured model provider."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from agi_coding_agent.comparison import (
    compare_execution_reports,
    load_execution_report,
    render_comparison,
)
from agi_coding_agent.context import ContextAssembler, format_context_warnings
from agi_coding_agent.execution import ExecutionRunner, agent_solver, load_execution_tasks
from agi_coding_agent.imports import ImportGraph
from agi_coding_agent.index import RepositoryIndex
from agi_coding_agent.memory import MemoryStore
from agi_coding_agent.policy import Policy
from agi_coding_agent.provider import ModelProvider, create_provider_from_env
from agi_coding_agent.runtime import Pricing
from agi_coding_agent.sandbox import docker_sandbox_factory
from agi_coding_agent.skills import SkillCatalog
from agi_coding_agent.symbols import SymbolIndex
from agi_coding_agent.tracing import JsonlTraceSink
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
    parser.add_argument("--extended-tools", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--allow-write", action="store_true", help="Grant workspace write tool")
    parser.add_argument("--allow-shell", action="store_true", help="Grant allowlisted shell tool")
    parser.add_argument("--fail-on-failure", action="store_true")
    parser.add_argument("--sandbox-image", default="python:3.11-slim")
    parser.add_argument("--max-context-chars", type=int, default=None)
    parser.add_argument("--max-cost-usd", type=float, default=None)
    parser.add_argument("--price-input-per-million", type=float, default=None)
    parser.add_argument("--price-output-per-million", type=float, default=None)
    parser.add_argument("--memory-file", type=Path, help="Approved memory JSONL for context")
    parser.add_argument("--skills-dir", type=Path, help="Declarative skill manifest directory for context")
    parser.add_argument("--index-file", type=Path, help="Prebuilt repository index JSON for context")
    parser.add_argument("--build-index", action="store_true", help="Build a repository index for context")
    parser.add_argument("--symbols", action="store_true")
    parser.add_argument("--imports", action="store_true")
    parser.add_argument("--scan-injection", action="store_true")
    parser.add_argument("--scan-secrets", action="store_true")
    parser.add_argument("--deny-path", action="append", default=[], help="Relative workspace path pattern to exclude")
    parser.add_argument("--context-workspace", type=Path, default=Path("."))
    parser.add_argument("--trace", type=Path, help="Write redacted JSONL events")
    parser.add_argument("--trajectory", type=Path, help="Append redacted trajectory metadata JSONL")
    parser.add_argument("--mine-failures", type=Path, help="Write deterministic failure mining report")
    parser.add_argument("--baseline-report", type=Path, default=None)
    parser.add_argument("--comparison-output", type=Path, default=None)
    parser.add_argument("--fail-on-regression", action="store_true")
    args = parser.parse_args()
    tasks = load_execution_tasks(args.suite)
    if not tasks:
        raise ValueError("execution suite is empty")
    denied_patterns = tuple(raw.strip() for raw in args.deny_path)
    if denied_patterns:
        Policy(denied_paths=denied_patterns)
    policy = Policy(
        allow_write=args.allow_write,
        allow_shell=args.allow_shell,
        denied_paths=denied_patterns,
    )
    pricing = None
    if args.price_input_per_million is not None or args.price_output_per_million is not None:
        if args.price_input_per_million is None or args.price_output_per_million is None:
            raise ValueError("both price input and output per million are required")
        pricing = Pricing(args.price_input_per_million, args.price_output_per_million)
    if args.max_cost_usd is not None and pricing is None:
        raise ValueError("price input/output per million are required when --max-cost-usd is set")
    context_provider = None
    memory_store = MemoryStore(args.memory_file) if args.memory_file is not None else None
    skill_catalog = SkillCatalog(args.skills_dir) if args.skills_dir is not None else None
    repository_index = None
    if args.index_file is not None:
        repository_index = RepositoryIndex.load(args.index_file)
    elif args.build_index:
        repository_index = RepositoryIndex.build(
            args.context_workspace, denied_paths=denied_patterns
        )
    symbol_index = (
        SymbolIndex.build(args.context_workspace, denied_paths=denied_patterns)
        if args.symbols
        else None
    )
    import_graph = (
        ImportGraph.build(args.context_workspace, denied_paths=denied_patterns)
        if args.imports
        else None
    )
    if (
        memory_store is not None
        or skill_catalog is not None
        or repository_index is not None
        or symbol_index is not None
        or import_graph is not None
        or args.scan_injection
        or args.scan_secrets
    ):
        assembler = ContextAssembler(
            memory_store=memory_store,
            skill_catalog=skill_catalog,
            repository_index=repository_index,
            symbol_index=symbol_index,
            import_graph=import_graph,
            scan_for_injection=args.scan_injection,
            scan_for_secrets=args.scan_secrets,
            denied_paths=denied_patterns,
        )

        def context_provider(prompt: str) -> str:
            packet = assembler.build(prompt, args.context_workspace)
            for warning in format_context_warnings(packet):
                print(warning, file=sys.stderr)
            return packet.text
    trace_sink = JsonlTraceSink(args.trace) if args.trace is not None else None
    solver = agent_solver(
        _provider(args.provider),
        policy=policy,
        max_steps=args.max_steps,
        sandbox_factory=docker_sandbox_factory(args.sandbox_image),
        pricing=pricing,
        max_cost_usd=args.max_cost_usd,
        max_context_chars=args.max_context_chars,
        context_provider=context_provider,
        sink=trace_sink,
        extended_tools=args.extended_tools,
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
    if args.baseline_report is not None:
        comparison = compare_execution_reports(
            load_execution_report(args.baseline_report), report
        )
        if args.comparison_output is not None:
            comparison.write(args.comparison_output)
        print(render_comparison(comparison))
        if args.fail_on_regression and (
            comparison.regressed > 0
            or (
                comparison.resolve_rate_delta is not None
                and comparison.resolve_rate_delta < 0
            )
        ):
            return 1
    if args.fail_on_failure and report.failed > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
