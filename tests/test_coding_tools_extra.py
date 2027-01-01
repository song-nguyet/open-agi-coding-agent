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


def test_repo_tool_search_repo_supports_path_prefix(workspace: Path) -> None:
    (workspace / "src").mkdir()
    (workspace / "other").mkdir()
    (workspace / "src" / "a.py").write_text("needle = 1\n", encoding="utf-8")
    (workspace / "other" / "b.py").write_text("needle = 2\n", encoding="utf-8")
    policy = Policy()
    registry = workspace_registry(WorkspaceTools(workspace, policy), extended=True)

    result = registry.invoke(
        ToolCall("1", "search_repo", {"query": "needle", "path_prefix": "src/"}),
        policy,
    )
    assert result.ok is True
    assert "src/a.py:1" in result.output
    assert "other/b.py" not in result.output

    invalid = registry.invoke(
        ToolCall("2", "search_repo", {"query": "needle", "path_prefix": 1}),
        policy,
    )
    assert invalid.ok is False

    specs = {spec.name: spec for spec in registry.specs()}
    properties = specs["search_repo"].parameters["properties"]
    assert isinstance(properties, dict)
    assert properties["path_prefix"]["type"] == "string"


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


def test_read_file_tool_supports_line_ranges(workspace: Path) -> None:
    (workspace / "lines.txt").write_text("one\ntwo\nthree\n", encoding="utf-8")
    registry = workspace_registry(WorkspaceTools(workspace, Policy()))
    full = registry.invoke(ToolCall("r0", "read_file", {"path": "lines.txt"}), Policy())
    assert full.ok and full.output == "one\ntwo\nthree\n"
    ranged = registry.invoke(
        ToolCall("r1", "read_file", {"path": "lines.txt", "start_line": 2, "end_line": 3}),
        Policy(),
    )
    assert ranged.ok and ranged.output == "two\nthree"
    start_only = registry.invoke(
        ToolCall("r2", "read_file", {"path": "lines.txt", "start_line": 2}), Policy()
    )
    assert start_only.ok and start_only.output == "two\nthree"
    end_only = registry.invoke(
        ToolCall("r3", "read_file", {"path": "lines.txt", "end_line": 1}), Policy()
    )
    assert end_only.ok and end_only.output == "one"
    for bad in (
        {"path": "lines.txt", "start_line": 0},
        {"path": "lines.txt", "start_line": True},
        {"path": "lines.txt", "start_line": 3, "end_line": 2},
        {"path": "lines.txt", "end_line": "2"},
    ):
        assert registry.invoke(ToolCall("bad", "read_file", bad), Policy()).ok is False


def test_delete_file_tool_in_extended_registry(workspace: Path) -> None:
    (workspace / "gone.txt").write_text("bye\n", encoding="utf-8")
    denied = workspace_registry(WorkspaceTools(workspace), extended=True).invoke(
        ToolCall("d0", "delete_file", {"path": "gone.txt"}), Policy()
    )
    assert denied.ok is False
    assert (workspace / "gone.txt").exists()
    policy = Policy(allow_write=True)
    registry = workspace_registry(WorkspaceTools(workspace, policy), extended=True)
    deleted = registry.invoke(ToolCall("d1", "delete_file", {"path": "gone.txt"}), policy)
    assert deleted.ok is True
    assert not (workspace / "gone.txt").exists()
    missing = registry.invoke(ToolCall("d2", "delete_file", {"path": "gone.txt"}), policy)
    assert missing.ok is False
    assert registry.invoke(ToolCall("d3", "delete_file", {"path": "."}), policy).ok is False


def test_sandboxed_tools_delegate_delete_file(workspace: Path) -> None:
    from agi_coding_agent.sandbox import SandboxedWorkspaceTools

    (workspace / "a.txt").write_text("x", encoding="utf-8")
    tools = SandboxedWorkspaceTools(workspace, Policy(allow_write=True), FakeSandbox())
    tools.delete_file("a.txt")
    assert not (workspace / "a.txt").exists()


def test_list_files_tool_supports_glob_pattern(workspace: Path) -> None:
    (workspace / "a.py").write_text("a", encoding="utf-8")
    (workspace / "b.txt").write_text("b", encoding="utf-8")
    (workspace / "pkg").mkdir()
    (workspace / "pkg" / "c.py").write_text("c", encoding="utf-8")
    registry = workspace_registry(WorkspaceTools(workspace), extended=True)
    py_files = registry.invoke(
        ToolCall("l1", "list_files", {"pattern": "*.py"}), Policy()
    )
    assert py_files.ok is True
    lines = set(py_files.output.splitlines())
    assert "a.py" in lines and "pkg/c.py" in lines
    assert "b.txt" not in lines
    assert registry.invoke(
        ToolCall("l2", "list_files", {"pattern": 1}), Policy()
    ).ok is False


def test_symbol_tools_respect_denied_paths(workspace: Path) -> None:
    (workspace / "secret.py").write_text(
        "from allowed import visible\n\ndef hidden():\n    pass\n\nvalue = hidden()\n",
        encoding="utf-8",
    )
    (workspace / "allowed.py").write_text("def visible():\n    return 1\n", encoding="utf-8")
    policy = Policy(denied_paths=("secret*",))
    registry = workspace_registry(WorkspaceTools(workspace, policy), extended=True)
    symbol = registry.invoke(ToolCall("1", "find_symbol", {"query": "hidden"}), policy)
    assert symbol.ok is True
    assert symbol.output == "no symbols"
    refs = registry.invoke(ToolCall("2", "find_references", {"name": "hidden"}), policy)
    assert refs.ok is True
    assert refs.output == "no references"
    visible = registry.invoke(ToolCall("3", "find_symbol", {"query": "visible"}), policy)
    assert visible.ok is True
    assert "visible" in visible.output
    imports = registry.invoke(ToolCall("4", "find_imports", {}), policy)
    assert imports.ok is True
    assert "secret.py" not in imports.output
    hidden_imports = registry.invoke(
        ToolCall("5", "find_imports", {"path": "secret.py"}), policy
    )
    assert hidden_imports.ok is True
    assert hidden_imports.output == "no imports"


def test_run_verification_supports_all_checks(workspace: Path) -> None:
    sandbox = FakeSandbox()
    policy = Policy(allow_shell=True, allowed_commands=("pytest", "ruff", "mypy"))
    registry = workspace_registry(
        SandboxedWorkspaceTools(workspace, policy, sandbox), extended=True
    )
    result = registry.invoke(ToolCall("a1", "run_verification", {"check": "all"}), policy)
    assert result.ok is True
    assert sandbox.commands == [
        ["pytest", "-q"],
        ["ruff", "check", "."],
        ["mypy", "src"],
    ]
    assert "test:" in result.output
    assert "lint:" in result.output
    assert "type:" in result.output
