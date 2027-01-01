"""Bind workspace primitives into the policy-checked tool registry."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, cast

from .imports import ImportGraph
from .patch import apply_unified_patch
from .policy import Policy
from .registry import ToolRegistry, ToolSpec
from .repository import PatchTool, RepositoryReader, SearchHit
from .sandbox import SandboxResult
from .symbols import SymbolIndex, find_references
from .tools import ShellResult

MAX_SEARCH_OUTPUT_CHARS = 8_000


class ToolArgumentError(ValueError):
    """Raised when a tool call has malformed arguments."""


class _ToolAwareProvider(Protocol):
    tools: tuple[ToolSpec, ...]


def advertise_tool_specs(provider: object, registry: ToolRegistry) -> None:
    if not hasattr(provider, "tools"):
        return
    try:
        cast(_ToolAwareProvider, provider).tools = registry.specs()
    except (AttributeError, TypeError):
        return


class WorkspaceToolset(Protocol):
    workspace: Path
    policy: Policy

    def read_file(self, relative_path: str) -> str:
        ...

    def write_file(self, relative_path: str, content: str) -> None:
        ...

    def search_files(
        self, needle: str, max_hits: int = 50, path_prefix: str | None = None
    ) -> tuple[SearchHit, ...]:
        ...

    def replace_in_file(self, relative_path: str, old_text: str, new_text: str) -> None:
        ...

    def delete_file(self, relative_path: str) -> None:
        ...

    def run_shell(self, argv: list[str], timeout_seconds: float = 30.0) -> ShellResult | SandboxResult:
        ...


_VERIFICATION_COMMANDS: dict[str, tuple[str, ...]] = {
    "test": ("pytest", "-q"),
    "lint": ("ruff", "check", "."),
    "type": ("mypy", "src"),
}


def _object_schema(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required}


def workspace_registry(tools: WorkspaceToolset, *, extended: bool = False) -> ToolRegistry:
    """Register read/write/search/replace/shell tools under the tools' policy.

    With extended=True, additional list_files, sha256-guarded patch_file,
    search_repo alias, and fixed-command run_verification tools are added.
    """
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            "read_file",
            "read",
            "Read a UTF-8 file inside the approved workspace, optionally limited to line range.",
            _object_schema(
                {
                    "path": {"type": "string"},
                    "start_line": {"type": "integer", "minimum": 1},
                    "end_line": {"type": "integer", "minimum": 1},
                },
                ["path"],
            ),
        ),
        lambda args: _read_file(tools, args),
    )
    registry.register(
        ToolSpec(
            "write_file",
            "write",
            "Atomically write a UTF-8 file inside the approved workspace.",
            _object_schema(
                {"path": {"type": "string"}, "content": {"type": "string"}},
                ["path", "content"],
            ),
        ),
        lambda args: _write(tools, args),
    )
    registry.register(
        ToolSpec(
            "search_files",
            "read",
            "Search workspace files for a literal string.",
            _object_schema(
                {
                    "needle": {"type": "string"},
                    "max_hits": {"type": "integer", "minimum": 1, "maximum": 200},
                    "path_prefix": {"type": "string"},
                },
                ["needle"],
            ),
        ),
        lambda args: _search(tools, args),
    )
    registry.register(
        ToolSpec(
            "replace_in_file",
            "write",
            "Atomically replace one unique literal text match inside a workspace file.",
            _object_schema(
                {
                    "path": {"type": "string"},
                    "old_text": {"type": "string"},
                    "new_text": {"type": "string"},
                },
                ["path", "old_text", "new_text"],
            ),
        ),
        lambda args: _replace(tools, args),
    )
    registry.register(
        ToolSpec(
            "run_shell",
            "shell",
            "Run an allowlisted command inside the approved workspace.",
            _object_schema(
                {
                    "argv": {"type": "array", "items": {"type": "string"}},
                    "timeout_seconds": {"type": "number"},
                },
                ["argv"],
            ),
        ),
        lambda args: _shell(tools, args),
    )
    if extended:
        reader = RepositoryReader(tools.workspace, tools.policy)
        patch = PatchTool(tools.workspace, tools.policy)
        registry.register(
            ToolSpec(
                "search_repo",
                "read",
                "Search workspace files for a literal string.",
                _object_schema(
                    {
                        "query": {"type": "string"},
                        "max_hits": {"type": "integer", "minimum": 1, "maximum": 100},
                        "path_prefix": {"type": "string"},
                    },
                    ["query"],
                ),
            ),
            lambda args: _search_repo(tools, args),
        )
        registry.register(
            ToolSpec(
                "list_files",
                "read",
                "List workspace files (excluding .git), optionally filtered by glob.",
                _object_schema(
                    {
                        "limit": {"type": "integer", "minimum": 1, "maximum": 500},
                        "pattern": {"type": "string"},
                    },
                    [],
                ),
            ),
            lambda args: _list_files(reader, args),
        )
        registry.register(
            ToolSpec(
                "patch_file",
                "write",
                "Replace a file only if its current sha256 matches.",
                _object_schema(
                    {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                        "expected_sha256": {"type": "string"},
                    },
                    ["path", "content", "expected_sha256"],
                ),
            ),
            lambda args: _patch(patch, args),
        )
        registry.register(
            ToolSpec(
                "find_symbol",
                "read",
                "Search Python definitions (classes, functions, methods) by name or signature.",
                _object_schema(
                    {
                        "query": {"type": "string"},
                        "kinds": {
                            "type": "array",
                            "items": {"type": "string", "enum": ["class", "function", "method"]},
                        },
                        "path_prefix": {"type": "string"},
                        "max_results": {"type": "integer", "minimum": 1, "maximum": 100},
                    },
                    ["query"],
                ),
            ),
            lambda args: _find_symbol(tools, args),
        )
        registry.register(
            ToolSpec(
                "find_imports",
                "read",
                "Inspect internal Python import edges or cycles for a path/module.",
                _object_schema(
                    {
                        "path": {"type": "string"},
                        "module": {"type": "string"},
                        "cycles": {"type": "boolean"},
                    },
                    [],
                ),
            ),
            lambda args: _find_imports(tools, args),
        )
        registry.register(
            ToolSpec(
                "find_references",
                "read",
                "Find Python name/attribute references by literal name.",
                _object_schema(
                    {
                        "name": {"type": "string"},
                        "max_results": {"type": "integer", "minimum": 1, "maximum": 100},
                    },
                    ["name"],
                ),
            ),
            lambda args: _find_references(tools, args),
        )
        registry.register(
            ToolSpec(
                "delete_file",
                "write",
                "Delete a regular file inside the approved workspace.",
                _object_schema({"path": {"type": "string"}}, ["path"]),
            ),
            lambda args: _delete_file(tools, args),
        )
        registry.register(
            ToolSpec(
                "apply_patch",
                "write",
                "Apply a strict unified diff atomically inside the workspace.",
                _object_schema(
                    {
                        "patch": {"type": "string"},
                        "dry_run": {"type": "boolean"},
                    },
                    ["patch"],
                ),
            ),
            lambda args: _apply_patch_tool(tools, args),
        )
        registry.register(
            ToolSpec(
                "run_verification",
                "shell",
                "Run a fixed test, lint, or type check command.",
                _object_schema(
                    {"check": {"type": "string", "enum": ["test", "lint", "type", "all"]}},
                    ["check"],
                ),
            ),
            lambda args: _verification(tools, args),
        )
    return registry


def _string_arg(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str):
        raise ToolArgumentError(f"{key} must be a string")
    return value


def _read_file(tools: WorkspaceToolset, args: dict[str, Any]) -> str:
    content = tools.read_file(_string_arg(args, "path"))
    start = args.get("start_line")
    end = args.get("end_line")
    if start is None and end is None:
        return content
    if start is not None and (
        isinstance(start, bool) or not isinstance(start, int) or start < 1
    ):
        raise ToolArgumentError("start_line must be a positive integer")
    if end is not None and (
        isinstance(end, bool) or not isinstance(end, int) or end < 1
    ):
        raise ToolArgumentError("end_line must be a positive integer")
    if start is not None and end is not None and end < start:
        raise ToolArgumentError("end_line must be >= start_line")
    lines = content.splitlines()
    first = (start or 1) - 1
    return "\n".join(lines[first:end])


def _write(tools: WorkspaceToolset, args: dict[str, Any]) -> str:
    tools.write_file(_string_arg(args, "path"), _string_arg(args, "content"))
    return "written"


def _search(tools: WorkspaceToolset, args: dict[str, Any]) -> str:
    needle = _string_arg(args, "needle")
    if not needle.strip():
        raise ToolArgumentError("needle must not be blank")
    max_hits = args.get("max_hits", 50)
    if isinstance(max_hits, bool) or not isinstance(max_hits, int) or not 1 <= max_hits <= 200:
        raise ToolArgumentError("max_hits must be an integer between 1 and 200")
    path_prefix = args.get("path_prefix")
    if path_prefix is not None and not isinstance(path_prefix, str):
        raise ToolArgumentError("path_prefix must be a string")
    hits = tools.search_files(needle, max_hits=max_hits, path_prefix=path_prefix)
    if not hits:
        return "no matches"
    return "\n".join(f"{hit.path}:{hit.line}: {hit.text}" for hit in hits)[:MAX_SEARCH_OUTPUT_CHARS]


def _replace(tools: WorkspaceToolset, args: dict[str, Any]) -> str:
    old_text = _string_arg(args, "old_text")
    if not old_text:
        raise ToolArgumentError("old_text must not be empty")
    tools.replace_in_file(
        _string_arg(args, "path"),
        old_text,
        _string_arg(args, "new_text"),
    )
    return "replaced 1 occurrence"


def _search_repo(tools: WorkspaceToolset, args: dict[str, Any]) -> str:
    query = _string_arg(args, "query")
    max_hits = args.get("max_hits", 100)
    if not isinstance(max_hits, int) or isinstance(max_hits, bool) or max_hits < 1 or max_hits > 100:
        raise ToolArgumentError("max_hits must be an integer between 1 and 100")
    path_prefix = args.get("path_prefix")
    if path_prefix is not None and not isinstance(path_prefix, str):
        raise ToolArgumentError("path_prefix must be a string")
    hits = tools.search_files(query, max_hits=max_hits, path_prefix=path_prefix)
    if not hits:
        return "no matches"
    return "\n".join(f"{hit.path}:{hit.line}: {hit.text}" for hit in hits)[:MAX_SEARCH_OUTPUT_CHARS]


def _list_files(reader: RepositoryReader, args: dict[str, Any]) -> str:
    limit = args.get("limit", 200)
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 500:
        raise ToolArgumentError("limit must be an integer between 1 and 500")
    pattern = args.get("pattern")
    if pattern is not None and not isinstance(pattern, str):
        raise ToolArgumentError("pattern must be a string")
    return "\n".join(reader.list_files(limit=limit, pattern=pattern))


def _patch(patch: PatchTool, args: dict[str, Any]) -> str:
    updated = patch.replace(
        _string_arg(args, "path"),
        _string_arg(args, "content"),
        _string_arg(args, "expected_sha256"),
    )
    return f"sha256={updated.sha256}"


def _shell(tools: WorkspaceToolset, args: dict[str, Any]) -> str:
    argv = args.get("argv")
    if not isinstance(argv, list) or not all(isinstance(part, str) for part in argv):
        raise ToolArgumentError("argv must be a list of strings")
    timeout = args.get("timeout_seconds", 30.0)
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool):
        raise ToolArgumentError("timeout_seconds must be a number")
    result = tools.run_shell(argv, timeout_seconds=float(timeout))
    if result.timed_out:
        raise ToolArgumentError("command timed out")
    return f"exit_code={result.returncode}\n{result.output}"


def _find_symbol(tools: WorkspaceToolset, args: dict[str, Any]) -> str:
    query = _string_arg(args, "query")
    kinds = args.get("kinds")
    if kinds is not None and (
        not isinstance(kinds, list) or not all(isinstance(kind, str) for kind in kinds)
    ):
        raise ToolArgumentError("kinds must be a list of strings")
    path_prefix = args.get("path_prefix")
    if path_prefix is not None and not isinstance(path_prefix, str):
        raise ToolArgumentError("path_prefix must be a string")
    max_results = args.get("max_results", 50)
    if (
        isinstance(max_results, bool)
        or not isinstance(max_results, int)
        or not 1 <= max_results <= 100
    ):
        raise ToolArgumentError("max_results must be an integer between 1 and 100")
    index = SymbolIndex.build(
        tools.workspace, denied_paths=tools.policy.denied_paths
    )
    results = index.search(
        query,
        kinds=kinds,
        path_prefix=path_prefix,
        max_results=max_results,
    )
    if not results:
        return "no symbols"
    return "\n".join(
        f"{item.path}:{item.line}-{item.end_line} {item.kind} "
        f"{item.qualified_name} {item.signature}"
        for item in results
    )


def _find_imports(tools: WorkspaceToolset, args: dict[str, Any]) -> str:
    cycles = args.get("cycles", False)
    if not isinstance(cycles, bool):
        raise ToolArgumentError("cycles must be a boolean")
    path = args.get("path")
    if path is not None and (not isinstance(path, str) or not path):
        raise ToolArgumentError("path must be a non-empty string")
    module = args.get("module")
    if module is not None and not isinstance(module, str):
        raise ToolArgumentError("module must be a string")
    graph = ImportGraph.build(tools.workspace, denied_paths=tools.policy.denied_paths)
    if cycles:
        found = graph.cycles()
        if not found:
            return "no cycles"
        return "\n".join(" -> ".join(cycle) for cycle in found)
    lines: list[str] = []
    for edge in graph.edges:
        if path is not None and edge.source_path != path and edge.target_path != path:
            continue
        if module is not None and module.casefold() not in edge.module.casefold():
            continue
        destination = edge.target_path or edge.module
        lines.append(
            f"{edge.source_path}:{edge.line} -> {destination} ({edge.module})"
        )
        if len(lines) >= 100:
            break
    return "\n".join(lines) if lines else "no imports"


def _find_references(tools: WorkspaceToolset, args: dict[str, Any]) -> str:
    name = _string_arg(args, "name")
    max_results = args.get("max_results", 50)
    if (
        isinstance(max_results, bool)
        or not isinstance(max_results, int)
        or not 1 <= max_results <= 100
    ):
        raise ToolArgumentError("max_results must be an integer between 1 and 100")
    results = find_references(
        tools.workspace,
        name,
        max_results=max_results,
        denied_paths=tools.policy.denied_paths,
    )
    if not results:
        return "no references"
    return "\n".join(
        f"{item.path}:{item.line} {item.kind} {item.context}" for item in results
    )


def _delete_file(tools: WorkspaceToolset, args: dict[str, Any]) -> str:
    tools.delete_file(_string_arg(args, "path"))
    return "deleted"


def _apply_patch_tool(tools: WorkspaceToolset, args: dict[str, Any]) -> str:
    patch_text = _string_arg(args, "patch")
    dry_run = args.get("dry_run", False)
    if not isinstance(dry_run, bool):
        raise ToolArgumentError("dry_run must be a boolean")
    result = apply_unified_patch(tools.workspace, patch_text, tools.policy, dry_run=dry_run)
    labels = {"add": "added", "modify": "modified", "delete": "deleted"}
    prefix = "dry-run: " if result.dry_run else ""
    return prefix + "; ".join(
        f"{labels[stat.action]} {stat.path} (+{stat.added}/-{stat.removed})"
        for stat in result.files
    )


def _verification(tools: WorkspaceToolset, args: dict[str, Any]) -> str:
    check = _string_arg(args, "check")
    names: tuple[str, ...]
    if check == "all":
        names = ("test", "lint", "type")
    elif check in _VERIFICATION_COMMANDS:
        names = (check,)
    else:
        raise ToolArgumentError("check must be one of test, lint, type, all")
    outputs: list[str] = []
    for name in names:
        result = tools.run_shell(list(_VERIFICATION_COMMANDS[name]), timeout_seconds=120.0)
        if result.timed_out:
            raise ToolArgumentError(f"{name} verification timed out")
        outputs.append(f"{name}: exit_code={result.returncode}\n{result.output}")
    return "\n".join(outputs)
