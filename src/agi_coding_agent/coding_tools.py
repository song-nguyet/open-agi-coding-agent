"""Bind workspace primitives into the policy-checked tool registry."""

from __future__ import annotations

from typing import Any, Protocol

from .registry import ToolRegistry, ToolSpec
from .sandbox import SandboxResult
from .tools import ShellResult


class ToolArgumentError(ValueError):
    """Raised when a tool call has malformed arguments."""


class WorkspaceToolset(Protocol):
    def read_file(self, relative_path: str) -> str:
        ...

    def write_file(self, relative_path: str, content: str) -> None:
        ...

    def run_shell(self, argv: list[str], timeout_seconds: float = 30.0) -> ShellResult | SandboxResult:
        ...


def workspace_registry(tools: WorkspaceToolset) -> ToolRegistry:
    """Register read/write/shell workspace tools under the tools' policy."""
    registry = ToolRegistry()
    registry.register(
        ToolSpec("read_file", "read", "Read a UTF-8 file inside the approved workspace."),
        lambda args: tools.read_file(_string_arg(args, "path")),
    )
    registry.register(
        ToolSpec("write_file", "write", "Atomically write a UTF-8 file inside the approved workspace."),
        lambda args: _write(tools, args),
    )
    registry.register(
        ToolSpec("run_shell", "shell", "Run an allowlisted command inside the approved workspace."),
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
