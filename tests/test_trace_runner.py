import json
import subprocess
from pathlib import Path

from agi_coding_agent.policy import Policy
from agi_coding_agent.provider import ProviderResponse
from agi_coding_agent.sandbox import SandboxResult
from agi_coding_agent.verified_runner import VerifiedCodingRunner, VerifyCommand


class LocalSandbox:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace

    def run(self, argv: list[str]) -> SandboxResult:
        completed = subprocess.run(
            argv, cwd=self.workspace, capture_output=True, text=True, check=False
        )
        return SandboxResult(completed.returncode, completed.stdout + completed.stderr, False)


class DoneProvider:
    def complete(self, task, context):
        del task, context
        return ProviderResponse("done", tokens_used=1, done=True)


def test_verified_runner_writes_attempt_trace_when_requested(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    trace = tmp_path / "trace.jsonl"
    runner = VerifiedCodingRunner(
        workspace=workspace,
        provider=DoneProvider(),
        policy=Policy(allow_write=True, allow_shell=True, allowed_commands=("python",)),
        checkpoints_dir=tmp_path / "cp",
        verify_commands=[VerifyCommand("noop", ("python", "-c", "pass"))],
        sandbox_factory=LocalSandbox,
        trace_path=trace,
    )
    result = runner.run("Do work")
    assert result.status == "passed"
    lines = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines() if line]
    event_types = [line["event_type"] for line in lines]
    assert "provider.completed" in event_types
    assert "task.completed" in event_types
