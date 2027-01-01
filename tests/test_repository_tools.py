from pathlib import Path

import pytest

from agi_coding_agent.coding_tools import workspace_registry
from agi_coding_agent.policy import Policy, PolicyViolation
from agi_coding_agent.registry import ToolCall
from agi_coding_agent.sandbox import SandboxedWorkspaceTools, SandboxResult
from agi_coding_agent.tools import WorkspaceTools


class RecordingSandbox:
    def run(self, argv: list[str]) -> SandboxResult:
        del argv
        return SandboxResult(0, "ok", False)


def test_workspace_registry_searches_and_replaces_files(workspace: Path) -> None:
    (workspace / "src.py").write_text("alpha = 1\nalpha = 2\nbeta = 3\n", encoding="utf-8")
    policy = Policy(allow_write=True)
    tools = workspace_registry(WorkspaceTools(workspace, policy))

    search = tools.invoke(ToolCall("s1", "search_files", {"needle": "alpha"}), policy)
    assert search.ok
    assert "src.py:1: alpha = 1" in search.output
    assert "src.py:2: alpha = 2" in search.output
    assert "beta" not in search.output

    replace = tools.invoke(
        ToolCall(
            "r1",
            "replace_in_file",
            {"path": "src.py", "old_text": "beta = 3", "new_text": "beta = 4"},
        ),
        policy,
    )
    assert replace.ok
    assert replace.output == "replaced 1 occurrence"
    assert (workspace / "src.py").read_text(encoding="utf-8") == "alpha = 1\nalpha = 2\nbeta = 4\n"


def test_replace_in_file_requires_write_policy_and_unique_match(workspace: Path) -> None:
    target = workspace / "app.py"
    target.write_text("value = 1\nvalue = 2\n", encoding="utf-8")
    read_only = workspace_registry(WorkspaceTools(workspace, Policy()))
    denied = read_only.invoke(
        ToolCall(
            "r1",
            "replace_in_file",
            {"path": "app.py", "old_text": "value = 1", "new_text": "value = 3"},
        ),
        Policy(),
    )
    assert denied.ok is False
    assert target.read_text(encoding="utf-8") == "value = 1\nvalue = 2\n"

    writable = workspace_registry(WorkspaceTools(workspace, Policy(allow_write=True)))
    ambiguous = writable.invoke(
        ToolCall(
            "r2",
            "replace_in_file",
            {"path": "app.py", "old_text": "value", "new_text": "other"},
        ),
        Policy(allow_write=True),
    )
    assert ambiguous.ok is False
    missing = writable.invoke(
        ToolCall(
            "r3",
            "replace_in_file",
            {"path": "app.py", "old_text": "absent", "new_text": "x"},
        ),
        Policy(allow_write=True),
    )
    assert missing.ok is False
    assert target.read_text(encoding="utf-8") == "value = 1\nvalue = 2\n"


def test_replace_in_file_rejects_traversal_and_blank_old_text(workspace: Path) -> None:
    outside = workspace.parent / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    tools = WorkspaceTools(workspace, Policy(allow_write=True))
    with pytest.raises(PolicyViolation):
        tools.replace_in_file("../outside.txt", "secret", "changed")
    (workspace / "a.txt").write_text("abc", encoding="utf-8")
    with pytest.raises(ValueError):
        tools.replace_in_file("a.txt", "", "x")
    assert outside.read_text(encoding="utf-8") == "secret"


def test_search_files_argument_validation(workspace: Path) -> None:
    (workspace / "a.txt").write_text("hello\n", encoding="utf-8")
    tools = workspace_registry(WorkspaceTools(workspace))
    assert tools.invoke(ToolCall("s1", "search_files", {"needle": "hello"}), Policy()).ok
    assert not tools.invoke(ToolCall("s2", "search_files", {"needle": ""}), Policy()).ok
    assert not tools.invoke(ToolCall("s3", "search_files", {"needle": 1}), Policy()).ok
    assert not tools.invoke(ToolCall("s4", "search_files", {"needle": "hello", "max_hits": 0}), Policy()).ok
    assert not tools.invoke(ToolCall("s5", "search_files", {"needle": "hello", "max_hits": True}), Policy()).ok
    assert not tools.invoke(
        ToolCall("r1", "replace_in_file", {"path": "a.txt", "old_text": "x"}),
        Policy(allow_write=True),
    ).ok


def test_workspace_tool_specs_include_argument_schemas(tmp_path: Path) -> None:
    specs = {spec.name: spec for spec in workspace_registry(WorkspaceTools(tmp_path)).specs()}
    assert specs["read_file"].parameters["required"] == ["path"]
    assert specs["write_file"].parameters["required"] == ["path", "content"]
    assert specs["search_files"].parameters["required"] == ["needle"]
    assert specs["replace_in_file"].parameters["required"] == ["path", "old_text", "new_text"]
    assert specs["run_shell"].parameters["required"] == ["argv"]
    properties = specs["search_files"].parameters["properties"]
    assert isinstance(properties, dict)
    assert properties["needle"]["type"] == "string"


def test_registry_lists_tool_specs_and_agent_solver_advertises_them(tmp_path: Path) -> None:
    from agi_coding_agent.execution import ExecutionTask, agent_solver
    from agi_coding_agent.provider import ProviderResponse

    class ToolAwareProvider:
        def __init__(self) -> None:
            self.tools: tuple[object, ...] = ()

        def complete(self, task, context):
            del task, context
            return ProviderResponse("done", tokens_used=1, done=True)

    provider = ToolAwareProvider()
    solver = agent_solver(provider, policy=Policy(allow_write=True))
    task = ExecutionTask("t", "prompt", tmp_path, (("python", "-c", "pass"),))
    solver(task, tmp_path)
    names = [spec.name for spec in provider.tools]
    assert names == [
        "read_file",
        "write_file",
        "search_files",
        "replace_in_file",
        "run_shell",
    ]


def test_sandboxed_workspace_tools_delegate_search_and_replace(workspace: Path) -> None:
    (workspace / "a.txt").write_text("hello world\n", encoding="utf-8")
    tools = SandboxedWorkspaceTools(
        workspace,
        Policy(allow_write=True),
        RecordingSandbox(),
    )
    hits = tools.search_files("world")
    assert [(hit.path, hit.line, hit.text) for hit in hits] == [("a.txt", 1, "hello world")]
    tools.replace_in_file("a.txt", "world", "agent")
    assert (workspace / "a.txt").read_text(encoding="utf-8") == "hello agent\n"


def test_search_and_list_respect_denied_paths(workspace: Path) -> None:
    from agi_coding_agent.repository import RepositoryReader

    (workspace / "allowed.txt").write_text("needle allowed\n", encoding="utf-8")
    (workspace / "secret.txt").write_text("needle secret\n", encoding="utf-8")
    policy = Policy(denied_paths=("secret*",))
    reader = RepositoryReader(workspace, policy)
    assert reader.list_files() == ("allowed.txt",)
    assert [hit.path for hit in reader.search("needle")] == ["allowed.txt"]
    tools = workspace_registry(WorkspaceTools(workspace, policy), extended=True)
    search = tools.invoke(ToolCall("1", "search_repo", {"query": "needle"}), policy)
    assert search.ok and "allowed.txt" in search.output
    assert "secret.txt" not in search.output
    listing = tools.invoke(ToolCall("2", "list_files", {}), policy)
    assert listing.ok and listing.output == "allowed.txt"


def test_search_files_supports_path_prefix(workspace: Path) -> None:
    (workspace / "src").mkdir()
    (workspace / "other").mkdir()
    (workspace / "src" / "a.py").write_text("needle = 1\n", encoding="utf-8")
    (workspace / "other" / "b.py").write_text("needle = 2\n", encoding="utf-8")
    policy = Policy()
    tools = workspace_registry(WorkspaceTools(workspace, policy))
    result = tools.invoke(
        ToolCall("s1", "search_files", {"needle": "needle", "path_prefix": "src/"}),
        policy,
    )
    assert result.ok is True
    assert "src/a.py:1" in result.output
    assert "other/b.py" not in result.output
    invalid = tools.invoke(
        ToolCall("s2", "search_files", {"needle": "needle", "path_prefix": 1}), policy
    )
    assert invalid.ok is False


def test_repository_search_skips_files_over_byte_budget(workspace: Path) -> None:
    from agi_coding_agent.repository import RepositoryReader

    (workspace / "a_large.txt").write_text("needle " + "x" * 1000, encoding="utf-8")
    (workspace / "z_small.txt").write_text("needle ok\n", encoding="utf-8")
    reader = RepositoryReader(workspace, Policy())
    hits = reader.search("needle", max_bytes=50)
    assert [(hit.path, hit.line) for hit in hits] == [("z_small.txt", 1)]


def test_repository_reader_rejects_missing_workspace(tmp_path: Path) -> None:
    from agi_coding_agent.repository import RepositoryReader

    with pytest.raises(ValueError):
        RepositoryReader(tmp_path / "missing")
