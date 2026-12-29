import subprocess
from pathlib import Path

import pytest

from agi_coding_agent.policy import Policy
from agi_coding_agent.sandbox import SandboxedWorkspaceTools, SandboxResult


class RecordingSandbox:
    def __init__(self) -> None:
        self.commands: list[list[str]] = []

    def run(self, argv: list[str]) -> SandboxResult:
        self.commands.append(argv)
        return SandboxResult(0, "ok", False)


def test_sandboxed_tools_delegate_files_and_enforce_policy(workspace: Path) -> None:
    sandbox = RecordingSandbox()
    tools = SandboxedWorkspaceTools(workspace, Policy(), sandbox)
    (workspace / "a.txt").write_text("hello", encoding="utf-8")
    assert tools.read_file("a.txt") == "hello"
    with pytest.raises(PermissionError):
        tools.write_file("b.txt", "no")
    with pytest.raises(PermissionError):
        tools.run_shell(["python", "-c", "print(1)"])


def test_sandboxed_shell_rejects_unsafe_commands(workspace: Path) -> None:
    sandbox = RecordingSandbox()
    policy = Policy(allow_shell=True, allowed_commands=("pytest",))
    tools = SandboxedWorkspaceTools(workspace, policy, sandbox)
    with pytest.raises(PermissionError):
        tools.run_shell(["python", "-c", "print(1)"])
    with pytest.raises(PermissionError):
        tools.run_shell(["/usr/bin/pytest"])
    with pytest.raises(ValueError):
        tools.run_shell([])
    with pytest.raises(ValueError):
        tools.run_shell(["pytest", "bad\x00arg"])
    with pytest.raises(ValueError):
        tools.run_shell(["pytest"], timeout_seconds=0)
    assert sandbox.commands == []


def test_sandboxed_shell_runs_in_sandbox(workspace: Path) -> None:
    sandbox = RecordingSandbox()
    tools = SandboxedWorkspaceTools(
        workspace, Policy(allow_shell=True, allowed_commands=("pytest",)), sandbox
    )
    result = tools.run_shell(["pytest", "-q"])
    assert result.returncode == 0
    assert sandbox.commands == [["pytest", "-q"]]


class LocalSandbox:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace

    def run(self, argv: list[str]) -> SandboxResult:
        completed = subprocess.run(
            argv, cwd=self.workspace, capture_output=True, text=True, check=False
        )
        return SandboxResult(completed.returncode, completed.stdout + completed.stderr, False)


def test_agent_solver_can_use_sandboxed_tools_for_shell(tmp_path: Path) -> None:
    from agi_coding_agent.execution import agent_solver
    from agi_coding_agent.provider import ProviderResponse
    from agi_coding_agent.registry import ToolCall

    class ShellProvider:
        def __init__(self) -> None:
            self.calls = 0

        def complete(self, task, context):
            del task
            self.calls += 1
            if self.calls == 1:
                return ProviderResponse(
                    "",
                    tokens_used=1,
                    done=False,
                    tool_calls=(
                        ToolCall("c1", "run_shell", {"argv": ["python", "-c", "print(42)"]}),
                    ),
                )
            assert "42" in context
            return ProviderResponse("done", tokens_used=1, done=True)

    solver = agent_solver(
        ShellProvider(),
        policy=Policy(allow_shell=True, allowed_commands=("python",)),
        sandbox_factory=LocalSandbox,
    )
    task = __import__("agi_coding_agent.execution", fromlist=["ExecutionTask"]).ExecutionTask(
        "t", "run shell", tmp_path, (("python", "-c", "pass"),)
    )
    solver(task, tmp_path)
    assert (tmp_path).exists()
