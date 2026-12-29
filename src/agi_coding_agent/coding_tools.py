"""Bind workspace primitives into the policy-checked tool registry."""

from __future__ import annotations

from typing import Any, Protocol

from .registry import ToolRegistry, ToolSpec
from .repository import SearchHit
from .sandbox import SandboxResult
from .tools import ShellResult

MAX_SEARCH_OUTPUT_CHARS = 8_000


class ToolArgumentError(ValueError):
    """Raised when a tool call has malformed arguments."""


class WorkspaceToolset(Protocol):
    def read_file(self, relative_path: str) -> str:
        ...

    def write_file(self, relative_path: str, content: str) -> None:
        ...

    def search_files(self, needle: str, max_hits: int = 50) -> tuple[SearchHit, ...]:
        ...

    def replace_in_file(self, relative_path: str, old_text: str, new_text: str) -> None:
        ...

    def run_shell(self, argv: list[str], timeout_seconds: float = 30.0) -> ShellResult | SandboxResult:
        ...


def _object_schema(
    properties: dict[str, Any],
    required: list[str],
) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required}


def workspace_registry(tools: WorkspaceToolset) -> ToolRegistry:
    """Register read/write/shell workspace tools under the tools' policy."""
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            "read_file",
            "read",
            "Read a UTF-8 file inside the approved workspace.",
            _object_schema({"path": {"type": "string"}}, ["path"]),
        ),
        lambda args: tools.read_file(_string_arg(args, "path")),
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
    return registry


def _string_arg(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str):
        raise ToolArgumentError(f"{key} must be a string")
    return value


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
    hits = tools.search_files(needle, max_hits=max_hits)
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
