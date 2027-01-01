"""Run issue -> verified fix -> offline draft PR preview."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

from agi_coding_agent.context import ContextAssembler, format_context_warnings
from agi_coding_agent.github_draft import IssueInput
from agi_coding_agent.imports import ImportGraph
from agi_coding_agent.index import RepositoryIndex
from agi_coding_agent.memory import MemoryStore
from agi_coding_agent.pipeline import DraftFixPipeline
from agi_coding_agent.policy import Policy
from agi_coding_agent.provider import create_provider_from_env
from agi_coding_agent.reviewer import DiffReviewer
from agi_coding_agent.runtime import resolve_pricing
from agi_coding_agent.sandbox import docker_sandbox_factory
from agi_coding_agent.skills import SkillCatalog
from agi_coding_agent.symbols import SymbolIndex
from agi_coding_agent.trajectory import TrajectoryStore, mine_failures, records_from_verified_result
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
    parser.add_argument("--deny-path", action="append", default=[], help="Denied workspace path glob")
    parser.add_argument("--check", action="append", choices=sorted(CHECKS), default=[])
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--extended-tools", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--output", type=Path, default=Path("build/fix-pipeline-result.json"))
    parser.add_argument("--memory-file", type=Path, help="Approved memory JSONL to build context from")
    parser.add_argument("--skills-dir", type=Path, help="Declarative skill manifest directory for context")
    parser.add_argument("--index-file", type=Path, help="Prebuilt repository index JSON for context retrieval")
    parser.add_argument("--build-index", action="store_true", help="Build a repository index for context retrieval")
    parser.add_argument("--symbols", action="store_true")
    parser.add_argument("--imports", action="store_true")
    parser.add_argument("--scan-injection", action="store_true")
    parser.add_argument("--scan-secrets", action="store_true")
    parser.add_argument("--review-provider", default=None, help="Optional provider for a diff review gate")
    parser.add_argument("--review-model", default=None)
    parser.add_argument("--trace", type=Path, default=None)
    parser.add_argument("--trajectory", type=Path, default=None)
    parser.add_argument("--mine-failures", type=Path, default=None)
    parser.add_argument("--sandbox-image", default="python:3.11-slim")
    parser.add_argument("--max-context-chars", type=int, default=None)
    parser.add_argument("--max-cost-usd", type=float, default=None)
    parser.add_argument("--max-total-cost-usd", type=float, default=None)
    parser.add_argument("--price-input-per-million", type=float, default=None)
    parser.add_argument("--price-output-per-million", type=float, default=None)
    args = parser.parse_args()
    denied_patterns = tuple(raw.strip() for raw in args.deny_path)
    if denied_patterns:
        Policy(denied_paths=denied_patterns)
    selected = args.check or ["test"]
    commands = [VerifyCommand(name, CHECKS[name]) for name in selected]
    policy = Policy(allow_write=True, allow_shell=True, denied_paths=denied_patterns)
    context_provider = None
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
            packet = assembler.build(prompt, args.workspace)
            for line in format_context_warnings(packet):
                print(line, file=sys.stderr)
            return packet.text
    try:
        pricing, max_cost_usd = resolve_pricing(
            args.price_input_per_million,
            args.price_output_per_million,
            args.max_cost_usd,
        )
    except ValueError as exc:
        raise SystemExit(f"error: {exc}") from exc
    reviewer = None
    if args.review_provider is not None:
        review_env = dict(os.environ)
        if args.review_model:
            review_env["AGI_MODEL_NAME"] = args.review_model
        reviewer = DiffReviewer(
            create_provider_from_env(args.review_provider, review_env),
            pricing=pricing,
            max_cost_usd=max_cost_usd,
            max_total_cost_usd=args.max_total_cost_usd,
        )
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
                context_provider=context_provider,
                reviewer=reviewer,
                trace_path=args.trace,
                sandbox_factory=docker_sandbox_factory(args.sandbox_image),
                pricing=pricing,
                max_cost_usd=max_cost_usd,
                max_total_cost_usd=args.max_total_cost_usd,
                max_context_chars=args.max_context_chars,
                extended_tools=args.extended_tools,
            )
            result = pipeline.run()
        except ValueError as exc:
            raise SystemExit(f"error: {exc}") from exc
    result.write(args.output)
    if args.trajectory is not None:
        store = TrajectoryStore(args.trajectory)
        existing = {record.record_id for record in store.records()}
        model = os.environ.get("AGI_MODEL_NAME", "").strip() or "unknown"
        for record in records_from_verified_result(
            result.verified,
            task_id=f"issue-{args.issue_number}",
            provider=args.provider,
            model=model,
        ):
            if record.record_id not in existing:
                store.add(record)
                existing.add(record.record_id)
    fingerprint  = result.preview.fingerprint() if result.preview is not None else None
    review = getattr(result, "review", None)
    review_verdict = review.verdict if review is not None else "none"
    if args.mine_failures is not None:
        if args.trajectory is None:
            raise SystemExit("error: --mine-failures requires --trajectory")
        mine_failures(TrajectoryStore(args.trajectory).records()).write(args.mine_failures)
    print(
        f"status={result.status} attempts={len(result.verified.attempts)} "
        f"changed={len(result.changed_files)} review={review_verdict} "
        f"preview={fingerprint} report={args.output}"
    )
    return 0 if result.status == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
