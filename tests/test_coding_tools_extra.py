from pathlib import Path

import pytest

from agi_coding_agent.coding_tools import workspace_registry
from agi_coding_agent.policy import Policy
from agi_coding_agent.registry import ToolCall
from agi_coding_agent.sandbox import SandboxedWorkspaceTools, SandboxResult
from agi_coding_agent.tools import WorkspaceTools


class FakeSandbox:
    def __init__(self) -> None:
        self.commands: list[list[str]] = []

    def run(self, argv: list[str]) -> SandboxResult:
        self.commands.append(argv)
        return SandboxResult(0, "ok", False)


def test_repo_tools_search_list_and_patch(workspace: Path) -> None:
    (workspace / "a.py").write_text("line1\nneedle here\n", encoding="utf-8")
    (workspace / "b.txt").write_text("other\n", encoding="utf-8")
    tools = WorkspaceTools(workspace, Policy(allow_write=True))
    registry = workspace_registry(tools, extended=True)

    search = registry.invoke(ToolCall("1", "search_repo", {"query": "needle"}), tools.policy)
    assert search.ok is True
    assert "a.py:2: needle here" in search.output

    listing = registry.invoke(ToolCall("2", "list_files", {}), tools.policy)
    assert listing.ok is True
    assert "a.py" in listing.output
    assert "b.txt" in listing.output

    denied = workspace_registry(WorkspaceTools(workspace), extended=True).invoke(
        ToolCall("3", "patch_file", {"path": "a.py", "content": "x", "expected_sha256": "bad"}),
        Policy(),
    )
    assert denied.ok is False

    current = tools.read_file("a.py")
    import hashlib

    sha = hashlib.sha256(current.encode()).hexdigest()
    patched = registry.invoke(
        ToolCall("4", "patch_file", {"path": "a.py", "content": "fixed\n", "expected_sha256": sha}),
        tools.policy,
    )
    assert patched.ok is True
    assert "sha256=" in patched.output
    assert (workspace / "a.py").read_text(encoding="utf-8") == "fixed\n"

    stale = registry.invoke(
        ToolCall("5", "patch_file", {"path": "a.py", "content": "again\n", "expected_sha256": sha}),
        tools.policy,
    )
    assert stale.ok is False


def test_repo_tool_arguments_are_validated(workspace: Path) -> None:
    registry = workspace_registry(WorkspaceTools(workspace), extended=True)
    assert registry.invoke(ToolCall("1", "search_repo", {}), Policy()).ok is False
    assert registry.invoke(ToolCall("2", "search_repo", {"query": "x", "max_hits": True}), Policy()).ok is False
    assert registry.invoke(ToolCall("3", "list_files", {"limit": 0}), Policy()).ok is False
    assert registry.invoke(ToolCall("4", "patch_file", {"path": 1}), Policy()).ok is False


def test_run_verification_maps_fixed_commands_through_sandbox(workspace: Path) -> None:
    sandbox = FakeSandbox()
    policy = Policy(allow_shell=True, allowed_commands=("pytest", "ruff", "mypy"))
    tools = SandboxedWorkspaceTools(workspace, policy, sandbox)
    registry = workspace_registry(tools, extended=True)

    result = registry.invoke(ToolCall("1", "run_verification", {"check": "test"}), policy)
    assert result.ok is True
    assert sandbox.commands == [["pytest", "-q"]]
    assert registry.invoke(ToolCall("2", "run_verification", {"check": "lint"}), policy).ok is True
    assert sandbox.commands[-1] == ["ruff", "check", "."]
    assert registry.invoke(ToolCall("3", "run_verification", {"check": "type"}), policy).ok is True
    assert sandbox.commands[-1] == ["mypy", "src"]
    assert registry.invoke(ToolCall("4", "run_verification", {"check": "rm"}), policy).ok is False
    assert registry.invoke(ToolCall("5", "run_verification", {"check": "test"}), Policy()).ok is False


def test_sandboxed_policy_violation_is_caught_by_registry(workspace: Path) -> None:
    from agi_coding_agent.policy import PolicyViolation

    policy = Policy(allow_shell=True, allowed_commands=("pytest",))
    tools = SandboxedWorkspaceTools(workspace, policy, FakeSandbox())
    with pytest.raises(PolicyViolation):
        tools.run_shell(["/usr/bin/pytest"])
