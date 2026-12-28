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
