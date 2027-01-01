"""Run one approval-gated improvement cycle over an execution suite."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from agi_coding_agent.context import ContextAssembler, format_context_warnings
from agi_coding_agent.execution import agent_solver, load_execution_tasks
from agi_coding_agent.imports import ImportGraph
from agi_coding_agent.improvement import ImprovementCycle
from agi_coding_agent.index import RepositoryIndex
from agi_coding_agent.memory import MemoryStore
from agi_coding_agent.policy import Policy
from agi_coding_agent.provider import create_provider_from_env
from agi_coding_agent.sandbox import DockerSandbox
from agi_coding_agent.self_improve import PromotionApproval
from agi_coding_agent.skills import SkillCatalog
from agi_coding_agent.symbols import SymbolIndex
from agi_coding_agent.tracing import JsonlTraceSink
from agi_coding_agent.trajectory import TrajectoryStore


def _solver(
    provider_name: str,
    model: str | None,
    policy: Policy,
    context_provider=None,
    sink: JsonlTraceSink | None = None,
    extended_tools: bool = True,
):
    env = dict(os.environ)
    if model:
        env["AGI_MODEL_NAME"] = model
    provider = create_provider_from_env(provider_name, env)
    return agent_solver(
        provider,
        policy=policy,
        sandbox_factory=DockerSandbox,
        context_provider=context_provider,
        sink=sink,
        extended_tools=extended_tools,
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trajectory", type=Path, required=True)
    parser.add_argument("--extended-tools", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--suite", type=Path, default=Path("evals/execution"))
    parser.add_argument("--baseline-provider", required=True)
    parser.add_argument("--deny-path", action="append", default=[], help="Denied workspace path glob")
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
    parser.add_argument("--memory-file", type=Path, help="Approved memory JSONL for context")
    parser.add_argument("--index-file", type=Path, help="Prebuilt repository index JSON for context")
    parser.add_argument("--build-index", action="store_true", help="Build a repository index for context")
    parser.add_argument("--symbols", action="store_true")
    parser.add_argument("--imports", action="store_true")
    parser.add_argument("--scan-injection", action="store_true")
    parser.add_argument("--scan-secrets", action="store_true")
    parser.add_argument("--context-workspace", type=Path, default=Path("."))
    parser.add_argument("--trace", type=Path, default=None, help="Write redacted JSONL events")
    parser.add_argument("--output", type=Path, default=Path("build/improvement-cycle.json"))
    args = parser.parse_args()
    denied_patterns = tuple(raw.strip() for raw in args.deny_path)
    if denied_patterns:
        Policy(denied_paths=denied_patterns)
    tasks = load_execution_tasks(args.suite)
    if not tasks:
        raise SystemExit("error: execution suite is empty")
    policy = Policy(allow_write=True, allow_shell=True, denied_paths=denied_patterns)
    approval = None
    if args.approval_operator is not None or args.approval_fingerprint is not None:
        if not args.approval_operator or not args.approval_fingerprint:
            raise SystemExit("error: approval requires both operator and fingerprint")
        approval = PromotionApproval(args.approval_fingerprint, args.approval_operator)
    context_provider = None
    memory_store = MemoryStore(args.memory_file) if args.memory_file is not None else None
    skill_catalog = (
        SkillCatalog(args.skills_dir)
        if args.skills_dir is not None and args.skills_dir.is_dir()
        else None
    )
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
            denied_paths=denied_patterns,
            scan_for_injection=args.scan_injection,
            scan_for_secrets=args.scan_secrets,
        )
        def context_provider(prompt: str) -> str:
            packet = assembler.build(prompt, args.context_workspace)
            for line in format_context_warnings(packet):
                print(line, file=sys.stderr)
            return packet.text
    trace_sink = JsonlTraceSink(args.trace) if args.trace is not None else None
    cycle = ImprovementCycle(
        TrajectoryStore(args.trajectory),
        tasks,
        min_support=args.min_support,
    )
    try:
        result = cycle.run(
            baseline_solver=_solver(
                args.baseline_provider,
                args.baseline_model,
                policy,
                context_provider,
                trace_sink,
                args.extended_tools,
            ),
            candidate_solver=_solver(
                args.candidate_provider,
                args.candidate_model,
                policy,
                context_provider,
                trace_sink,
                args.extended_tools,
            ),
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
