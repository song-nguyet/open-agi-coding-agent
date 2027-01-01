from pathlib import Path

import pytest

from agi_coding_agent.policy import PolicyViolation
from agi_coding_agent.tools import WorkspaceTools


def test_symlink_escape_is_denied(workspace: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    link = workspace / "link.txt"
    link.symlink_to(outside)
    with pytest.raises(PolicyViolation):
        WorkspaceTools(workspace).read_file("link.txt")


def test_network_and_shell_are_default_denied(workspace: Path) -> None:
    tools = WorkspaceTools(workspace)
    with pytest.raises(PolicyViolation):
        tools.run_shell(["curl", "https://example.com"])


def test_shell_tool_does_not_inherit_secret_environment(workspace, monkeypatch) -> None:
    from agi_coding_agent.policy import Policy
    from agi_coding_agent.tools import WorkspaceTools

    monkeypatch.setenv("SECRET_TOKEN", "sk-should-not-leak")
    tools = WorkspaceTools(
        workspace,
        Policy(allow_shell=True, allowed_commands=("python",)),
    )
    result = tools.run_shell(
        ["python", "-c", "import os; print(os.environ.get('SECRET_TOKEN', 'missing'))"]
    )
    assert result.returncode == 0
    assert "sk-should-not-leak" not in result.output
    assert "missing" in result.output
