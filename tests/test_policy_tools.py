from pathlib import Path

import pytest

from agi_coding_agent.policy import Policy, PolicyViolation
from agi_coding_agent.tools import WorkspaceTools


def test_read_is_workspace_scoped(workspace: Path) -> None:
    (workspace / "hello.txt").write_text("hello", encoding="utf-8")
    tools = WorkspaceTools(workspace)
    assert tools.read_file("hello.txt") == "hello"


def test_traversal_is_denied(workspace: Path) -> None:
    tools = WorkspaceTools(workspace)
    with pytest.raises(PolicyViolation):
        tools.read_file("../outside.txt")


def test_write_is_denied_by_default(workspace: Path) -> None:
    tools = WorkspaceTools(workspace)
    with pytest.raises(PolicyViolation):
        tools.write_file("new.txt", "no")


def test_write_requires_explicit_policy(workspace: Path) -> None:
    tools = WorkspaceTools(workspace, Policy(allow_write=True))
    tools.write_file("new.txt", "yes")
    assert (workspace / "new.txt").read_text(encoding="utf-8") == "yes"


def test_policy_denied_path_patterns_block_read_and_write(workspace: Path) -> None:
    (workspace / "secrets").mkdir()
    (workspace / "secrets" / "key.txt").write_text("hidden", encoding="utf-8")
    (workspace / "app.env").write_text("A=1\n", encoding="utf-8")
    policy = Policy(
        allow_write=True,
        denied_paths=("secrets/*", "*.env"),
    )
    tools = WorkspaceTools(workspace, policy)
    with pytest.raises(PolicyViolation):
        tools.read_file("secrets/key.txt")
    with pytest.raises(PolicyViolation):
        tools.read_file("app.env")
    with pytest.raises(PolicyViolation):
        tools.write_file("other.env", "no")
    tools.write_file("safe.txt", "yes")
    assert tools.read_file("safe.txt") == "yes"
    with pytest.raises(ValueError):
        Policy(denied_paths=("",))
    with pytest.raises(ValueError):
        Policy(denied_paths=("/absolute",))
    with pytest.raises(ValueError):
        Policy(denied_paths=("../escape",))


def test_write_file_rejects_directory_and_file_parent_targets(workspace: Path) -> None:
    tools = WorkspaceTools(workspace, Policy(allow_write=True))
    (workspace / "dir").mkdir()
    with pytest.raises(ValueError):
        tools.write_file("dir", "no")
    (workspace / "blocker").write_text("file", encoding="utf-8")
    with pytest.raises(ValueError):
        tools.write_file("blocker/child.txt", "no")
    assert sorted(item.name for item in workspace.iterdir()) == ["blocker", "dir"]
