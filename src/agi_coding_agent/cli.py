"""Offline-safe command-line interface."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from . import __version__
from .agent import Agent
from .checkpoint import WorkspaceCheckpoint
from .coding_tools import WorkspaceToolset, workspace_registry
from .comparison import compare_execution_reports, load_execution_report, render_comparison
from .config import ConfigurationError, Settings
from .context import ContextAssembler, format_context_warnings
from .execution import load_execution_tasks
from .github_draft import IssueInput, preview_from_issue
from .imports import ImportGraph
from .index import RepositoryIndex
from .injection import InjectionScanner
from .memory import MemoryStore
from .models import Task
from .overview import analyze_repository
from .patch import apply_unified_patch
from .policy import DEFAULT_ALLOWED_COMMANDS, Policy
from .provider import (
    PROVIDER_PRESETS,
    ModelProvider,
    ProviderError,
    create_provider_from_env,
)
from .registry import ToolRegistry
from .repository import RepositoryReader
from .reviewer import DiffReviewer
from .runtime import Pricing, resolve_pricing
from .sandbox import DockerSandbox, SandboxConfig, SandboxedWorkspaceTools
from .secrets import SecretScanner
from .skills import SkillCatalog
from .symbols import SymbolIndex, find_references
from .tools import WorkspaceTools
from .tracing import JsonlTraceSink, load_trace, redact, render_trace
from .trajectory import TrajectoryStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agi-coding-agent", description="Plan coding tasks safely.")
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    plan = subparsers.add_parser("plan", help="Create a deterministic, planning-only task plan")
    plan.add_argument("prompt", help="Coding task to plan")
    plan.add_argument("--workspace", default=None, help="Approved workspace path (default: AGI_WORKSPACE)")
    plan.add_argument("--json", action="store_true", help="Emit structured JSON")
    plan.add_argument("--output", type=Path, default=None, help="Write plan result to a file")
    run = subparsers.add_parser("run", help="Run the bounded agent runtime")
    run.add_argument("prompt", help="Coding task to run")
    run.add_argument("--workspace", default=None, help="Approved workspace path (default: AGI_WORKSPACE)")
    run.add_argument("--json", action="store_true", help="Emit structured JSON")
    run.add_argument("--allow-write", action="store_true", help="Grant workspace file write tools")
    run.add_argument("--allow-shell", action="store_true", help="Grant allowlisted shell tools in Docker sandbox")
    run.add_argument(
        "--deny-path",
        action="append",
        default=[],
        help="Relative workspace path pattern denied to tools (repeatable)",
    )
    run.add_argument(
        "--allow-command",
        action="append",
        default=[],
        help="Additional executable name allowed for shell tools (repeatable)",
    )
    run.add_argument(
        "--sandbox-image",
        default="python:3.11-slim",
        help="Container image used when --allow-shell is enabled",
    )
    run.add_argument("--memory-file", type=Path, help="Approved memory JSONL to build context from")
    run.add_argument("--index-file", type=Path, help="Prebuilt repository index JSON for context retrieval")
    run.add_argument("--build-index", action="store_true", help="Build a repository index for context retrieval")
    run.add_argument("--skills-dir", type=Path, help="Declarative skill manifest directory")
    run.add_argument("--symbols", action="store_true", help="Include relevant Python symbols in context")
    run.add_argument("--imports", action="store_true", help="Include relevant internal import edges in context")
    run.add_argument("--scan-injection", action="store_true", help="Warn about prompt-injection patterns in context")
    run.add_argument("--scan-secrets", action="store_true", help="Warn about secret tokens in context")
    run.add_argument("--max-context-chars", type=int, default=None)
    run.add_argument("--max-cost-usd", type=float, default=None)
    run.add_argument("--price-input-per-million", type=float, default=None)
    run.add_argument("--price-output-per-million", type=float, default=None)
    run.add_argument("--trace", type=Path, default=None, help="Write redacted JSONL events to this path")
    run.add_argument("--output", type=Path, default=None, help="Write final result to a file")
    draft = subparsers.add_parser("draft-preview", help="Preview a draft PR payload without network access")
    draft.add_argument("repository", help="GitHub owner/name")
    draft.add_argument("issue_number", type=int)
    draft.add_argument("title")
    draft.add_argument("head", help="Already-pushed branch name")
    draft.add_argument("--base", default="main")
    draft.add_argument("--body", default="")
    trajectory = subparsers.add_parser("trajectory", help="Summarize a redacted trajectory JSONL store")
    trajectory.add_argument("path", type=Path)
    trajectory.add_argument("--json", action="store_true")
    trace = subparsers.add_parser("trace", help="Display a redacted JSONL trace log")
    trace.add_argument("path", help="Path to a JSONL trace file")
    trace.add_argument("--limit", type=int, default=1000, help="Maximum number of events")
    trace.add_argument("--event-type", action="append", default=[], help="Filter by event type")
    trace.add_argument("--contains", default=None, help="Filter by case-insensitive message/metadata substring")
    trace.add_argument("--summary", action="store_true", help="Print counts by event type")
    trace.add_argument("--json", action="store_true", help="Emit structured JSON")
    review = subparsers.add_parser("review", help="Review a unified diff with a configured provider")
    review.add_argument("diff_path", type=Path)
    review.add_argument("--title", default=None, help="Optional change title for the review request")
    review.add_argument("--request", default="Review the proposed change")
    review.add_argument("--max-diff-chars", type=int, default=12_000)
    review.add_argument("--output", type=Path, default=None)
    review.add_argument("--price-input-per-million", type=float, default=None)
    review.add_argument("--price-output-per-million", type=float, default=None)
    review.add_argument("--max-cost-usd", type=float, default=None)
    review.add_argument("--json", action="store_true", help="Emit structured JSON")
    apply_patch = subparsers.add_parser("apply-patch", help="Apply a strict unified diff to the workspace")
    apply_patch.add_argument("patch_path", type=Path)
    apply_patch.add_argument("--workspace", default=None, help="Approved workspace path (default: AGI_WORKSPACE)")
    apply_patch.add_argument("--allow-write", action="store_true", help="Grant workspace write capability")
    apply_patch.add_argument("--dry-run", action="store_true", help="Validate and preview without writing")
    apply_patch.add_argument("--deny-path", action="append", default=[], help="Denied workspace path glob")
    apply_patch.add_argument("--json", action="store_true", help="Emit structured JSON")
    context = subparsers.add_parser("context", help="Preview assembled deterministic context")
    context.add_argument("prompt")
    context.add_argument("--workspace", default=None, help="Approved workspace path (default: AGI_WORKSPACE)")
    context.add_argument("--memory-file", type=Path, help="Approved memory JSONL")
    context.add_argument("--index-file", type=Path, help="Prebuilt repository index JSON")
    context.add_argument("--build-index", action="store_true")
    context.add_argument("--skills-dir", type=Path, help="Declarative skill manifest directory")
    context.add_argument("--symbols", action="store_true", help="Include relevant Python symbols in context")
    context.add_argument("--imports", action="store_true", help="Include relevant internal import edges in context")
    context.add_argument("--scan-injection", action="store_true", help="Scan assembled context and workspace files")
    context.add_argument("--scan-secrets", action="store_true", help="Scan assembled context and workspace files for secret tokens")
    context.add_argument("--deny-path", action="append", default=[], help="Relative workspace path pattern to exclude")
    context.add_argument("--max-chars", type=int, default=4000)
    context.add_argument("--output", type=Path, default=None, help="Write rendered context to a file")
    context.add_argument("--json", action="store_true", help="Emit structured JSON")
    skills = subparsers.add_parser("skills", help="List validated skill manifests from a catalog directory")
    skills.add_argument("directory", type=Path)
    skills.add_argument("--json", action="store_true", help="Emit structured JSON")
    memory = subparsers.add_parser("memory", help="Inspect or delete local memory records")
    memory_sub = memory.add_subparsers(dest="memory_command", required=True)
    memory_list = memory_sub.add_parser("list", help="List memory records")
    memory_list.add_argument("--memory-file", type=Path, required=True)
    memory_list.add_argument("--approved-only", action="store_true")
    memory_list.add_argument("--query", default=None)
    memory_list.add_argument("--json", action="store_true")
    memory_stats = memory_sub.add_parser("stats", help="Summarize memory record states")
    memory_stats.add_argument("--memory-file", type=Path, required=True)
    memory_stats.add_argument("--json", action="store_true")
    memory_prune = memory_sub.add_parser("prune", help="Remove expired memory records")
    memory_prune.add_argument("--memory-file", type=Path, required=True)
    memory_prune.add_argument("--json", action="store_true")
    memory_search = memory_sub.add_parser("search", help="Search approved memory records")
    memory_search.add_argument("--memory-file", type=Path, required=True)
    memory_search.add_argument("--query", required=True)
    memory_search.add_argument("--limit", type=int, default=10)
    memory_search.add_argument("--include-unapproved", action="store_true")
    memory_search.add_argument("--json", action="store_true")
    memory_delete = memory_sub.add_parser("delete", help="Delete one memory record by id")
    memory_delete.add_argument("--memory-file", type=Path, required=True)
    memory_delete.add_argument("--record-id", required=True)
    checkpoint = subparsers.add_parser("checkpoint", help="Create, diff, patch, or restore workspace checkpoints")
    checkpoint_sub = checkpoint.add_subparsers(dest="checkpoint_command", required=True)
    for action in ("create", "diff", "patch", "restore", "list", "delete", "verify"):
        sub = checkpoint_sub.add_parser(action)
        sub.add_argument("--workspace", type=Path, required=True)
        sub.add_argument("--store", type=Path, required=True)
        if action not in {"create", "list"}:
            sub.add_argument("--checkpoint-id", required=True)
        if action == "patch":
            sub.add_argument("--max-chars", type=int, default=20_000)
        if action == "restore":
            sub.add_argument("--dry-run", action="store_true")
        if action in {"create", "diff", "patch", "list", "verify"}:
            sub.add_argument("--json", action="store_true")
    files = subparsers.add_parser("files", help="List workspace files with optional glob and deny patterns")
    files.add_argument("--workspace", default=None)
    files.add_argument("--pattern", default=None)
    files.add_argument("--limit", type=int, default=200)
    files.add_argument("--deny-path", action="append", default=[])
    files.add_argument("--json", action="store_true")
    search = subparsers.add_parser("search", help="Search workspace files for a literal string")
    search.add_argument("query")
    search.add_argument("--workspace", default=None)
    search.add_argument("--path-prefix", default=None)
    search.add_argument("--max-hits", type=int, default=50)
    search.add_argument("--deny-path", action="append", default=[])
    search.add_argument("--json", action="store_true")
    overview = subparsers.add_parser("overview", help="Summarize repository structure and safety signals")
    overview.add_argument("directory", type=Path)
    overview.add_argument("--scan-injection", action="store_true")
    overview.add_argument("--scan-secrets", action="store_true")
    overview.add_argument("--deny-path", action="append", default=[], help="Relative workspace path pattern to exclude")
    overview.add_argument("--output", type=Path, default=None)
    overview.add_argument("--json", action="store_true")
    imports = subparsers.add_parser("imports", help="Build and inspect the Python import graph")
    imports.add_argument("directory", type=Path)
    imports.add_argument("--cycles", action="store_true")
    imports.add_argument("--deny-path", action="append", default=[], help="Relative workspace path pattern to exclude")
    imports.add_argument("--output", type=Path, default=None)
    imports.add_argument("--json", action="store_true")
    scan_secrets = subparsers.add_parser("scan-secrets", help="Scan a text file for secret tokens")
    scan_secrets.add_argument("path", type=Path)
    scan_secrets.add_argument("--max-findings", type=int, default=50)
    scan_secrets.add_argument("--json", action="store_true")
    scan_injection = subparsers.add_parser("scan-injection", help="Scan a text file for prompt-injection patterns")
    scan_injection.add_argument("path", type=Path)
    scan_injection.add_argument("--max-findings", type=int, default=50)
    scan_injection.add_argument("--json", action="store_true")
    symbols = subparsers.add_parser("symbols", help="Index and query Python definitions")
    symbols.add_argument("directory", type=Path)
    symbols.add_argument("--query", default=None)
    symbols.add_argument("--references", default=None)
    symbols.add_argument("--kind", action="append", choices=["class", "function", "method"], default=[])
    symbols.add_argument("--path-prefix", default=None)
    symbols.add_argument("--deny-path", action="append", default=[], help="Relative workspace path pattern to exclude")
    symbols.add_argument("--max-results", type=int, default=50)
    symbols.add_argument("--output", type=Path, default=None)
    symbols.add_argument("--json", action="store_true")
    doctor = subparsers.add_parser("doctor", help="Check workspace, provider, and Docker readiness")
    doctor.add_argument("--workspace", default=None)
    doctor.add_argument("--json", action="store_true")
    providers = subparsers.add_parser("providers", help="List built-in API provider presets")
    providers.add_argument("--json", action="store_true")
    validate_suite = subparsers.add_parser("validate-suite", help="Validate an execution task suite directory")
    validate_suite.add_argument("directory", type=Path)
    validate_suite.add_argument("--json", action="store_true")
    compare = subparsers.add_parser("compare-reports", help="Compare two execution report JSON files")
    compare.add_argument("baseline", type=Path)
    compare.add_argument("candidate", type=Path)
    compare.add_argument("--json", action="store_true")
    compare.add_argument("--output", type=Path, default=None)
    return parser


def _load_skill_catalog(path: Path | None) -> SkillCatalog | None:
    if path is None:
        return None
    try:
        return SkillCatalog(path)
    except (OSError, ValueError) as exc:
        raise ConfigurationError("skill catalog directory is invalid") from exc


MAX_CLI_TEXT_BYTES = 5_000_000


def _read_text_file(path: Path, label: str) -> str:
    if path.is_symlink() or not path.is_file():
        raise ConfigurationError(f"{label} file must be a regular file")
    try:
        if path.stat().st_size > MAX_CLI_TEXT_BYTES:
            raise ConfigurationError(f"{label} file exceeds size limit")
        return path.read_text(encoding="utf-8")
    except ConfigurationError:
        raise
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigurationError(f"cannot read {label} file") from exc


def _changed_files_from_diff(diff_text: str) -> tuple[tuple[str, str], ...]:
    changed: list[tuple[str, str]] = []
    seen: set[str] = set()
    lines = diff_text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.startswith("--- ") and index + 1 < len(lines) and lines[index + 1].startswith("+++ "):
            old_raw = line[4:].split("\t", 1)[0].strip()
            new_raw = lines[index + 1][4:].split("\t", 1)[0].strip()
            old_path = None if old_raw == "/dev/null" else old_raw.removeprefix("a/")
            new_path = None if new_raw == "/dev/null" else new_raw.removeprefix("b/")
            path = new_path or old_path
            if path is not None and path not in seen:
                seen.add(path)
                if old_path is None:
                    status = "added"
                elif new_path is None:
                    status = "removed"
                else:
                    status = "modified"
                changed.append((status, path))
            index += 2
            continue
        index += 1
    return tuple(changed)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        settings = Settings.from_env()
        workspace = getattr(args, "workspace", None) or str(settings.workspace)
        if args.command == "plan":
            result = Agent(max_steps=settings.max_steps).plan(
                Task(prompt=args.prompt, workspace=workspace)
            )
            if args.json:
                rendered_plan = json.dumps(result.to_dict(), indent=2, sort_keys=True)
            else:
                lines = [result.summary, *(f"{step.step_id}: {step.title}" for step in result.steps)]
                rendered_plan = "\n".join(lines)
            if args.output is not None:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(rendered_plan + "\n", encoding="utf-8")
            else:
                print(rendered_plan)
            return 0
        if args.command == "run":
            provider: ModelProvider | None = None
            if settings.provider not in {"none", "dry-run"}:
                provider = create_provider_from_env(settings.provider, os.environ)
            tools: ToolRegistry | None = None
            policy: Policy | None = None
            extra_commands: list[str] = []
            for raw_command in args.allow_command:
                command = raw_command.strip()
                if (
                    not command
                    or "/" in command
                    or "\\" in command
                    or any(ord(char) < 32 or char.isspace() for char in command)
                ):
                    raise ConfigurationError("invalid --allow-command value")
                if command not in extra_commands:
                    extra_commands.append(command)
            denied_patterns = tuple(raw.strip() for raw in args.deny_path)
            if denied_patterns and not (args.allow_write or args.allow_shell):
                Policy(denied_paths=denied_patterns)
            if args.allow_write or args.allow_shell:
                allowed_commands = tuple(
                    dict.fromkeys((*DEFAULT_ALLOWED_COMMANDS, *extra_commands))
                )
                policy = Policy(
                    allow_write=args.allow_write,
                    allow_shell=args.allow_shell,
                    allowed_commands=allowed_commands,
                    denied_paths=denied_patterns,
                )
                workspace_path = Path(workspace)
                toolset: WorkspaceToolset
                if args.allow_shell:
                    sandbox = DockerSandbox(
                        workspace_path, SandboxConfig(image=args.sandbox_image)
                    )
                    toolset = SandboxedWorkspaceTools(workspace_path, policy, sandbox)
                else:
                    toolset = WorkspaceTools(workspace_path, policy)
                tools = workspace_registry(toolset, extended=True)
            prompt = args.prompt
            memory_store = MemoryStore(args.memory_file) if args.memory_file is not None else None
            repository_index = None
            if args.index_file is not None:
                repository_index = RepositoryIndex.load(args.index_file)
            elif args.build_index:
                repository_index = RepositoryIndex.build(
                    Path(workspace), denied_paths=denied_patterns
                )
            skill_catalog = SkillCatalog(args.skills_dir) if args.skills_dir is not None else None
            symbol_index = (
                SymbolIndex.build(Path(workspace), denied_paths=denied_patterns)
                if args.symbols
                else None
            )
            import_graph = (
                ImportGraph.build(Path(workspace), denied_paths=denied_patterns)
                if args.imports
                else None
            )
            has_context_sources = (
                memory_store is not None
                or repository_index is not None
                or skill_catalog is not None
                or symbol_index is not None
                or import_graph is not None
            )
            if has_context_sources or args.scan_injection or args.scan_secrets:
                packet = ContextAssembler(
                    memory_store=memory_store,
                    skill_catalog=skill_catalog,
                    repository_index=repository_index,
                    symbol_index=symbol_index,
                    import_graph=import_graph,
                    scan_for_injection=args.scan_injection,
                    scan_for_secrets=args.scan_secrets,
                    denied_paths=denied_patterns,
                ).build(args.prompt, Path(workspace))
                for warning in format_context_warnings(packet):
                    print(warning, file=sys.stderr)
                if has_context_sources and packet.text:
                    prompt = f"{args.prompt}\n\n{packet.text}"
            price_input = (
                args.price_input_per_million
                if args.price_input_per_million is not None
                else settings.price_input_per_million
            )
            price_output = (
                args.price_output_per_million
                if args.price_output_per_million is not None
                else settings.price_output_per_million
            )
            pricing = None
            if price_input is not None or price_output is not None:
                if price_input is None or price_output is None:
                    raise ConfigurationError("both price input and output per million are required")
                pricing = Pricing(price_input, price_output)
            effective_max_cost = (
                args.max_cost_usd
                if args.max_cost_usd is not None
                else settings.max_cost_usd
            )
            if effective_max_cost is not None and pricing is None:
                raise ConfigurationError(
                    "price input/output per million are required when --max-cost-usd is set"
                )
            sink = JsonlTraceSink(args.trace) if args.trace is not None else None
            result = Agent(
                max_steps=settings.max_steps,
                max_tokens=settings.max_tokens,
                timeout_seconds=settings.timeout_seconds,
                max_context_chars=(
                    args.max_context_chars
                    if args.max_context_chars is not None
                    else settings.max_context_chars
                ),
                pricing=pricing,
                max_cost_usd=effective_max_cost,
            ).run(
                Task(prompt=prompt, workspace=workspace),
                provider=provider,
                sink=sink,
                tools=tools,
                policy=policy,
            )
            rendered = (
                json.dumps(result.to_dict(), indent=2, sort_keys=True)
                if args.json
                else result.summary
            )
            if args.output is not None:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(rendered + "\n", encoding="utf-8")
            else:
                print(rendered)
            return 0 if result.status == "completed" else 1
        if args.command == "draft-preview":
            preview = preview_from_issue(
                IssueInput(args.repository, args.issue_number, args.title, args.body),
                args.head,
                args.base,
            )
            print(json.dumps({**preview.__dict__, "fingerprint": preview.fingerprint()}, indent=2, sort_keys=True))
            return 0
        if args.command == "context":
            if args.max_chars < 1:
                raise ConfigurationError("--max-chars must be positive")
            denied_patterns = tuple(raw.strip() for raw in args.deny_path)
            if denied_patterns:
                Policy(denied_paths=denied_patterns)
            memory_store = MemoryStore(args.memory_file) if args.memory_file is not None else None
            repository_index = None
            if args.index_file is not None:
                repository_index = RepositoryIndex.load(args.index_file)
            elif args.build_index:
                repository_index = RepositoryIndex.build(
                    Path(workspace), denied_paths=denied_patterns
                )
            skill_catalog = SkillCatalog(args.skills_dir) if args.skills_dir is not None else None
            symbol_index = (
                SymbolIndex.build(Path(workspace), denied_paths=denied_patterns)
                if args.symbols
                else None
            )
            import_graph = (
                ImportGraph.build(Path(workspace), denied_paths=denied_patterns)
                if args.imports
                else None
            )
            packet = ContextAssembler(
                memory_store=memory_store,
                skill_catalog=skill_catalog,
                repository_index=repository_index,
                symbol_index=symbol_index,
                import_graph=import_graph,
                max_chars=args.max_chars,
                scan_for_injection=args.scan_injection,
                scan_for_secrets=args.scan_secrets,
                denied_paths=denied_patterns,
            ).build(args.prompt, Path(workspace))
            rendered = (
                json.dumps(packet.to_dict(), indent=2, sort_keys=True)
                if args.json
                else packet.text
            )
            if args.output is not None:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(rendered + "\n", encoding="utf-8")
            else:
                print(rendered)
            return 0
        if args.command == "files":
            denied_patterns = tuple(raw.strip() for raw in args.deny_path)
            policy = Policy(denied_paths=denied_patterns)
            listed = RepositoryReader(Path(workspace), policy).list_files(
                limit=args.limit, pattern=args.pattern
            )
            if args.json:
                print(json.dumps(list(listed), indent=2, sort_keys=True))
            else:
                for path in listed:
                    print(path)
            return 0
        if args.command == "search":
            denied_patterns = tuple(raw.strip() for raw in args.deny_path)
            policy = Policy(denied_paths=denied_patterns)
            hits = RepositoryReader(Path(workspace), policy).search(
                args.query,
                max_hits=args.max_hits,
                path_prefix=args.path_prefix,
            )
            safe_hits = [
                {"path": hit.path, "line": hit.line, "text": redact(hit.text, 1000)}
                for hit in hits
            ]
            if args.json:
                print(json.dumps(safe_hits, indent=2, sort_keys=True))
            elif not safe_hits:
                print("no matches")
            else:
                for hit in safe_hits:
                    print(f"{hit['path']}:{hit['line']}: {hit['text']}")
            return 0
        if args.command == "overview":
            denied_patterns = tuple(raw.strip() for raw in args.deny_path)
            if denied_patterns:
                Policy(denied_paths=denied_patterns)
            overview_result = analyze_repository(
                args.directory,
                scan_for_injection=args.scan_injection,
                scan_for_secrets=args.scan_secrets,
                denied_paths=denied_patterns,
            )
            if args.output is not None:
                overview_result.write(args.output)
            if args.json:
                print(json.dumps(overview_result.to_dict(), indent=2, sort_keys=True))
            else:
                print(
                    f"files={overview_result.file_count} symbols={overview_result.symbol_count} "
                    f"imports={overview_result.import_edge_count} "
                    f"cycles={len(overview_result.cycles)} "
                    f"injection={len(overview_result.injection_findings)} "
                    f"secrets={len(overview_result.secret_findings)}"
                )
            return 0
        if args.command == "imports":
            denied_patterns = tuple(raw.strip() for raw in args.deny_path)
            if denied_patterns:
                Policy(denied_paths=denied_patterns)
            graph = ImportGraph.build(args.directory, denied_paths=denied_patterns)
            if args.output is not None:
                graph.save(args.output)
            if args.cycles:
                cycles = graph.cycles()
                if args.json:
                    print(json.dumps([list(cycle) for cycle in cycles], indent=2, sort_keys=True))
                else:
                    for cycle in cycles:
                        print(" -> ".join(cycle))
                return 0
            if args.json:
                print(json.dumps([edge.to_dict() for edge in graph.edges], indent=2, sort_keys=True))
            else:
                for edge in graph.edges:
                    suffix = f" -> {edge.target_path}" if edge.target_path else ""
                    print(
                        f"{edge.source_path}:{edge.line} {edge.module}"
                        f"{' (relative)' if edge.relative else ''}{suffix}"
                    )
            return 0
        if args.command == "scan-secrets":
            text = _read_text_file(args.path, "text")
            secret_findings = SecretScanner().scan(text, max_findings=args.max_findings)
            secret_payload = {
                "file": str(args.path),
                "findings": [finding.to_dict() for finding in secret_findings],
            }
            if args.json:
                print(json.dumps(secret_payload, indent=2, sort_keys=True))
            else:
                if not secret_findings:
                    print("no secrets found")
                for secret_item in secret_findings:
                    print(
                        f"line {secret_item.line}: {secret_item.kind} {secret_item.excerpt}"
                    )
            return 1 if secret_findings else 0
        if args.command == "scan-injection":
            text = _read_text_file(args.path, "text")
            findings = InjectionScanner().scan(text, max_findings=args.max_findings)
            scan_payload = {
                "file": str(args.path),
                "findings": [finding.to_dict() for finding in findings],
            }
            if args.json:
                print(json.dumps(scan_payload, indent=2, sort_keys=True))
            else:
                if not findings:
                    print("no injection patterns found")
                for finding in findings:
                    print(
                        f"line {finding.line}: {finding.category} "
                        f"({finding.severity}) {finding.excerpt}"
                    )
            return 1 if findings else 0
        if args.command == "symbols":
            denied_patterns = tuple(raw.strip() for raw in args.deny_path)
            if denied_patterns:
                Policy(denied_paths=denied_patterns)
            index = SymbolIndex.build(
                args.directory, denied_paths=denied_patterns
            )
            if args.output is not None:
                index.save(args.output)
            if args.references is not None:
                refs = find_references(
                    args.directory,
                    args.references,
                    max_results=args.max_results,
                    denied_paths=denied_patterns,
                )
                if args.json:
                    print(
                        json.dumps(
                            [item.to_dict() for item in refs],
                            indent=2,
                            sort_keys=True,
                        )
                    )
                else:
                    for item in refs:
                        print(f"{item.path}:{item.line} {item.kind} {item.context}")
                return 0
            if args.query is not None:
                results = index.search(
                    args.query,
                    kinds=args.kind or None,
                    path_prefix=args.path_prefix,
                    max_results=args.max_results,
                )
            else:
                results = tuple(
                    symbol
                    for symbol in index.symbols
                    if (not args.kind or symbol.kind in args.kind)
                    and (args.path_prefix is None or symbol.path.startswith(args.path_prefix))
                )[: args.max_results]
            if args.json:
                print(
                    json.dumps(
                        [symbol_item.to_dict() for symbol_item in results],
                        indent=2,
                        sort_keys=True,
                    )
                )
            else:
                for symbol_item in results:
                    print(
                        f"{symbol_item.path}:{symbol_item.line}-{symbol_item.end_line} {symbol_item.kind} "
                        f"{symbol_item.qualified_name} {symbol_item.signature}"
                    )
            return 0
        if args.command == "providers":
            presets = [
                {
                    "name": name,
                    "kind": preset.kind,
                    "base_url": preset.base_url,
                    "api_key_env": preset.api_key_env,
                    "requires_api_key": preset.requires_api_key,
                    "configured": (
                        True
                        if not preset.requires_api_key
                        else bool(
                            os.environ.get("AGI_MODEL_API_KEY")
                            or (preset.api_key_env and os.environ.get(preset.api_key_env))
                        )
                    ),
                }
                for name, preset in sorted(PROVIDER_PRESETS.items())
            ]
            if args.json:
                print(json.dumps(presets, indent=2, sort_keys=True))
            else:
                for preset_item in presets:
                    key = preset_item["api_key_env"] or "-"
                    print(
                        f"{preset_item['name']} kind={preset_item['kind']} "
                        f"key={key} configured={str(preset_item['configured']).lower()} "
                        f"url={preset_item['base_url']}"
                    )
            return 0
        if args.command == "doctor":
            python_ok = sys.version_info >= (3, 11)
            workspace_ok = Path(workspace).is_dir()
            provider_name = settings.provider
            provider_ok = True
            provider_error = None
            if provider_name not in {"none", "dry-run"}:
                try:
                    create_provider_from_env(provider_name, os.environ)
                except (ValueError, ProviderError) as exc:
                    provider_ok = False
                    provider_error = redact(str(exc), 500)
            payload = {
                "python_ok": python_ok,
                "workspace": workspace,
                "workspace_ok": workspace_ok,
                "provider": provider_name,
                "provider_ok": provider_ok,
                "provider_error": provider_error,
                "docker_available": shutil.which("docker") is not None,
            }
            if args.json:
                print(json.dumps(payload, indent=2, sort_keys=True))
            else:
                print(f"python: {'ok' if python_ok else 'unsupported'}")
                print(f"workspace: {'ok' if workspace_ok else 'missing'} ({workspace})")
                print(
                    f"provider: {provider_name} "
                    + ("ok" if provider_ok else f"error: {provider_error}")
                )
                print(
                    "docker: "
                    + ("available" if payload["docker_available"] else "unavailable")
                )
            return 0 if python_ok and workspace_ok and provider_ok else 1
        if args.command == "validate-suite":
            tasks = load_execution_tasks(args.directory)
            if not tasks:
                raise ValueError("execution suite is empty")
            payload = {
                "task_count": len(tasks),
                "task_ids": [task.task_id for task in tasks],
            }
            if args.json:
                print(json.dumps(payload, indent=2, sort_keys=True))
            else:
                ids = ",".join(task.task_id for task in tasks)
                print(f"valid suite tasks={len(tasks)} ids={ids}")
            return 0
        if args.command == "compare-reports":
            comparison = compare_execution_reports(
                load_execution_report(args.baseline),
                load_execution_report(args.candidate),
            )
            if args.output is not None:
                comparison.write(args.output)
            if args.json:
                print(json.dumps(comparison.to_dict(), indent=2, sort_keys=True))
            else:
                print(render_comparison(comparison))
            return 0
        if args.command == "checkpoint":
            cp = WorkspaceCheckpoint(args.workspace, args.store)
            if args.checkpoint_command == "verify":
                issues = cp.verify(args.checkpoint_id)
                payload = {
                    "checkpoint_id": args.checkpoint_id,
                    "ok": not issues,
                    "issues": list(issues),
                }
                if args.json:
                    print(json.dumps(payload, indent=2, sort_keys=True))
                elif issues:
                    for issue in issues:
                        print(issue)
                else:
                    print("ok")
                return 0 if not issues else 1
            if args.checkpoint_command == "delete":
                cp.delete(args.checkpoint_id)
                print(f"deleted {args.checkpoint_id}")
                return 0
            if args.checkpoint_command == "list":
                invalid: list[tuple[str, str]] = []
                checkpoints = cp.list(
                    on_invalid=lambda checkpoint_id, error: invalid.append(
                        (checkpoint_id, str(error))
                    )
                )
                for checkpoint_id, error in invalid:
                    print(
                        f"warning: skipping invalid checkpoint {checkpoint_id}: {error}",
                        file=sys.stderr,
                    )
                list_payload = [
                    {
                        "checkpoint_id": checkpoint_item.checkpoint_id,
                        "manifest_path": str(checkpoint_item.manifest_path),
                        "file_count": checkpoint_item.file_count,
                        "total_bytes": checkpoint_item.total_bytes,
                    }
                    for checkpoint_item in checkpoints
                ]
                if args.json:
                    print(json.dumps(list_payload, indent=2, sort_keys=True))
                else:
                    for checkpoint_item in checkpoints:
                        print(
                            f"{checkpoint_item.checkpoint_id} files={checkpoint_item.file_count} "
                            f"bytes={checkpoint_item.total_bytes}"
                        )
                return 0
            if args.checkpoint_command == "create":
                created_cp = cp.create()
                payload = {
                    "checkpoint_id": created_cp.checkpoint_id,
                    "manifest_path": str(created_cp.manifest_path),
                    "file_count": created_cp.file_count,
                    "total_bytes": created_cp.total_bytes,
                }
                if args.json:
                    print(json.dumps(payload, indent=2, sort_keys=True))
                else:
                    print(
                        f"created {created_cp.checkpoint_id} files={created_cp.file_count} "
                        f"bytes={created_cp.total_bytes}"
                    )
                return 0
            if args.checkpoint_command == "diff":
                changes = cp.diff(args.checkpoint_id)
                if args.json:
                    print(json.dumps([[status, path] for status, path in changes]))
                else:
                    for status, path in changes:
                        print(f"{status} {path}")
                return 0
            if args.checkpoint_command == "patch":
                patch_text = cp.patch(args.checkpoint_id, max_chars=args.max_chars)
                if args.json:
                    print(
                        json.dumps(
                            {"checkpoint_id": args.checkpoint_id, "patch": patch_text},
                            indent=2,
                            sort_keys=True,
                        )
                    )
                else:
                    print(patch_text, end="" if patch_text.endswith("\n") else "\n")
                return 0
            if args.dry_run:
                changes = cp.diff(args.checkpoint_id)
                if not changes:
                    print("no changes")
                for status, path in changes:
                    print(f"{status} {path}")
                return 0
            cp.restore(args.checkpoint_id)
            print(f"restored {args.checkpoint_id}")
            return 0
        if args.command == "memory":
            store = MemoryStore(args.memory_file)
            if args.memory_command == "delete":
                if not store.delete(args.record_id):
                    print("record not found")
                    return 1
                print(f"deleted {args.record_id}")
                return 0
            if args.memory_command == "stats":
                stats = store.summary()
                if args.json:
                    print(json.dumps(stats, indent=2, sort_keys=True))
                else:
                    print(
                        f"total={stats['total']} approved={stats['approved']} "
                        f"pending={stats['pending']} expired={stats['expired']}"
                    )
                return 0
            if args.memory_command == "prune":
                pruned_count = store.prune_expired()
                if args.json:
                    print(json.dumps({"pruned": pruned_count}, sort_keys=True))
                else:
                    print(f"pruned {pruned_count}")
                return 0
            if args.memory_command == "search":
                found = store.search(
                    args.query,
                    limit=args.limit,
                    approved_only=not args.include_unapproved,
                )
                if args.json:
                    print(
                        json.dumps(
                            [
                                {
                                    "record_id": record.record_id,
                                    "content": record.content,
                                    "source": record.source,
                                    "confidence": record.confidence,
                                    "approved": record.approved,
                                }
                                for record in found
                            ],
                            indent=2,
                            sort_keys=True,
                        )
                    )
                else:
                    for record in found:
                        print(f"{record.record_id} {record.source}: {record.content}")
                return 0
            records = store.approved() if args.approved_only else store.records()
            if args.query:
                needle = args.query.casefold()
                records = tuple(
                    record
                    for record in records
                    if needle in record.content.casefold() or needle in record.source.casefold()
                )
            if args.json:
                print(
                    json.dumps(
                        [
                            {
                                "record_id": record.record_id,
                                "content": record.content,
                                "source": record.source,
                                "confidence": record.confidence,
                                "created_at": record.created_at,
                                "expires_at": record.expires_at,
                                "approved": record.approved,
                            }
                            for record in records
                        ],
                        indent=2,
                        sort_keys=True,
                    )
                )
            else:
                for record in records:
                    flag = "approved" if record.approved else "pending"
                    print(f"{record.record_id} [{flag}] {record.source}: {record.content}")
            return 0
        if args.command == "skills":
            catalog = _load_skill_catalog(args.directory)
            assert catalog is not None
            manifests = catalog.list()
            if args.json:
                print(
                    json.dumps(
                        [
                            {
                                "skill_id": manifest.skill_id,
                                "version": manifest.version,
                                "summary": manifest.summary,
                                "inputs": list(manifest.inputs),
                                "outputs": list(manifest.outputs),
                                "permissions": list(manifest.permissions),
                                "evaluation_refs": list(manifest.evaluation_refs),
                            }
                            for manifest in manifests
                        ],
                        indent=2,
                        sort_keys=True,
                    )
                )
            else:
                for manifest in manifests:
                    print(f"{manifest.skill_id} v{manifest.version}: {manifest.summary}")
            return 0
        if args.command == "trajectory":
            trajectory_summary = TrajectoryStore(args.path).summary()
            if args.json:
                print(json.dumps(trajectory_summary, indent=2, sort_keys=True))
            else:
                statuses = ", ".join(
                    f"{name}={count}"
                    for name, count in trajectory_summary["status_counts"].items()
                )
                failures = ", ".join(
                    f"{name}={count}"
                    for name, count in trajectory_summary["failure_counts"].items()
                )
                print(
                    f"total={trajectory_summary['total']} statuses=[{statuses}] "
                    f"failures=[{failures}]"
                )
            return 0
        if args.command == "trace":
            events = load_trace(Path(args.path), limit=args.limit)
            if args.event_type:
                allowed_types = set(args.event_type)
                events = tuple(event for event in events if event.event_type in allowed_types)
            if args.contains is not None:
                needle = args.contains.casefold()
                events = tuple(
                    event
                    for event in events
                    if needle in event.message.casefold()
                    or any(
                        needle in str(key).casefold() or needle in str(value).casefold()
                        for key, value in event.metadata.items()
                    )
                )
            if args.summary:
                counts: dict[str, int] = {}
                for event in events:
                    counts[event.event_type] = counts.get(event.event_type, 0) + 1
                ordered = dict(sorted(counts.items()))
                if args.json:
                    print(json.dumps(ordered, indent=2, sort_keys=True))
                else:
                    for name, count in ordered.items():
                        print(f"{name}: {count}")
                return 0
            if args.json:
                print(json.dumps([event.to_dict() for event in events], indent=2, sort_keys=True))
            else:
                print(render_trace(events))
            return 0
        if args.command == "review":
            diff_text = _read_text_file(args.diff_path, "diff")
            provider = create_provider_from_env(settings.provider, os.environ)
            pricing, max_cost_usd = resolve_pricing(
                args.price_input_per_million,
                args.price_output_per_million,
                args.max_cost_usd,
            )
            reviewer = DiffReviewer(
                provider,
                max_diff_chars=args.max_diff_chars,
                pricing=pricing,
                max_cost_usd=max_cost_usd,
            )
            request = args.request
            if args.title:
                request = f"{args.title}\n\n{args.request}"
            decision = reviewer.review(
                request, diff_text, _changed_files_from_diff(diff_text)
            )
            rendered = (
                json.dumps(decision.to_dict(), indent=2, sort_keys=True)
                if args.json
                else f"{decision.verdict}: {decision.summary}"
            )
            if args.output is not None:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(rendered + "\n", encoding="utf-8")
            else:
                print(rendered)
            return 0 if decision.approved else 1
        if args.command == "apply-patch":
            if not args.allow_write:
                raise ConfigurationError("--allow-write is required for apply-patch")
            patch_text = _read_text_file(args.patch_path, "patch")
            policy = Policy(
                allow_write=True,
                denied_paths=tuple(raw.strip() for raw in args.deny_path),
            )
            patch_result = apply_unified_patch(
                Path(workspace), patch_text, policy, dry_run=args.dry_run
            )
            if args.json:
                print(json.dumps(patch_result.to_dict(), indent=2, sort_keys=True))
            else:
                labels = {"add": "added", "modify": "modified", "delete": "deleted"}
                prefix = "dry-run: " if patch_result.dry_run else ""
                print(
                    prefix
                    + "; ".join(
                        f"{labels[stat.action]} {stat.path} (+{stat.added}/-{stat.removed})"
                        for stat in patch_result.files
                    )
                )
            return 0
        parser.error("unknown command")
    except (ConfigurationError, ValueError, PermissionError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
