import sys

import pytest

from agi_coding_agent.policy import Policy, PolicyViolation
from agi_coding_agent.tools import WorkspaceTools
from agi_coding_agent.verifier import Verifier


def test_verifier_requires_explicit_shell_permission(workspace) -> None:
    with pytest.raises(PolicyViolation):
        Verifier(workspace).command("python", [sys.executable, "-c", "print('x')"])


def test_verifier_runs_allowlisted_argv(workspace) -> None:
    tools = WorkspaceTools(workspace, Policy(allow_shell=True, allowed_commands=(sys.executable,)))
    result = Verifier(workspace, tools).command("python", [sys.executable, "-c", "print('ok')"])
    assert result.passed
    assert result.output.strip() == "ok"
