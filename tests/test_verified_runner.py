import json
import subprocess
from pathlib import Path

import pytest

from agi_coding_agent.policy import Policy, PolicyViolation
from agi_coding_agent.provider import ProviderResponse
from agi_coding_agent.registry import ToolCall
from agi_coding_agent.sandbox import SandboxResult
from agi_coding_agent.verified_runner import (
    VerifiedCodingRunner,
    VerifiedRunError,
    VerifyCommand,
)


class LocalSandbox:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace

    def run(self, argv: list[str]) -> SandboxResult:
        completed = subprocess.run(
            argv, cwd=self.workspace, capture_output=True, text=True, check=False
        )
        return SandboxResult(completed.returncode, completed.stdout + completed.stderr, False)


class TwoAttemptProvider:
    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.calls = 0

    def complete(self, task, context):
        del context
        self.calls += 1
        self.prompts.append(task.prompt)
        if self.calls % 2 == 1:
            fixed = "Previous attempt failed verification" in task.prompt
            body = "a + b" if fixed else "a - b"
            return ProviderResponse(
                "",
                tokens_used=3,
                done=False,
                tool_calls=(
                    ToolCall(
                        f"c{self.calls}",
                        "write_file",
                        {"path": "calc.py", "content": f"def add(a, b):\n    return {body}\n"},
                    ),
                ),
            )
        return ProviderResponse("done", tokens_used=2, done=True)


class AlwaysWrongProvider(TwoAttemptProvider):
    def complete(self, task, context):
        del context
        self.prompts.append(task.prompt)
        self.calls += 1
        if self.calls % 2 == 1:
            return ProviderResponse(
                "",
                tokens_used=1,
                done=False,
                tool_calls=(
                    ToolCall(
                        f"c{self.calls}",
                        "write_file",
                        {"path": "calc.py", "content": "def add(a, b):\n    return a * b\n"},
                    ),
                ),
            )
        return ProviderResponse("done", tokens_used=1, done=True)


def _workspace(tmp_path: Path) -> Path:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "calc.py").write_text("def add(a, b):\n    return 0\n", encoding="utf-8")
    return workspace


def _verify(tmp_path: Path) -> list[VerifyCommand]:
    return [
        VerifyCommand(
            "calc",
            ("python", "-c", "from calc import add; assert add(2, 3) == 5"),
        )
    ]


def _policy() -> Policy:
    return Policy(allow_write=True, allow_shell=True, allowed_commands=("python",))


def test_verified_runner_retries_with_failure_feedback(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    provider = TwoAttemptProvider()
    runner = VerifiedCodingRunner(
        workspace=workspace,
        provider=provider,
        policy=_policy(),
        sandbox_factory=LocalSandbox,
        checkpoints_dir=tmp_path / "checkpoints",
        verify_commands=_verify(tmp_path),
        max_attempts=2,
    )
    result = runner.run("Fix calc.add")
    assert result.status == "passed"
    assert result.restored is False
    assert len(result.attempts) == 2
    assert result.attempts[0].verification_passed is False
    assert result.attempts[1].verification_passed is True
    assert any("Previous attempt failed verification" in prompt for prompt in provider.prompts)
    assert (workspace / "calc.py").read_text(encoding="utf-8") == "def add(a, b):\n    return a + b\n"


def test_verified_runner_restores_workspace_after_exhausted_attempts(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    provider = AlwaysWrongProvider()
    runner = VerifiedCodingRunner(
        workspace=workspace,
        provider=provider,
        policy=_policy(),
        sandbox_factory=LocalSandbox,
        checkpoints_dir=tmp_path / "checkpoints",
        verify_commands=_verify(tmp_path),
        max_attempts=2,
    )
    result = runner.run("Fix calc.add")
    assert result.status == "failed"
    assert result.restored is True
    assert len(result.attempts) == 2
    assert (workspace / "calc.py").read_text(encoding="utf-8") == "def add(a, b):\n    return 0\n"


def test_verified_runner_requires_write_shell_and_valid_attempts(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    provider = TwoAttemptProvider()
    with pytest.raises(VerifiedRunError):
        VerifiedCodingRunner(
            workspace=workspace,
            provider=provider,
            policy=_policy(),
            sandbox_factory=LocalSandbox,
            checkpoints_dir=tmp_path / "cp",
            verify_commands=_verify(tmp_path),
            max_attempts=0,
        )
    with pytest.raises(VerifiedRunError):
        VerifiedCodingRunner(
            workspace=workspace,
            provider=provider,
            policy=_policy(),
            sandbox_factory=LocalSandbox,
            checkpoints_dir=tmp_path / "cp",
            verify_commands=[],
        )
    with pytest.raises(PolicyViolation):
        VerifiedCodingRunner(
            workspace=workspace,
            provider=provider,
            policy=Policy(allow_write=True),
            sandbox_factory=LocalSandbox,
            checkpoints_dir=tmp_path / "cp",
            verify_commands=_verify(tmp_path),
        ).run("Fix")


def test_verified_result_export(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    runner = VerifiedCodingRunner(
        workspace=workspace,
        provider=TwoAttemptProvider(),
        policy=_policy(),
        sandbox_factory=LocalSandbox,
        checkpoints_dir=tmp_path / "checkpoints",
        verify_commands=_verify(tmp_path),
        max_attempts=2,
    )
    result = runner.run("Fix calc.add")
    out = tmp_path / "result.json"
    result.write(out)
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["status"] == "passed"
    assert payload["attempts"][0]["verification_passed"] is False


def test_verified_runner_redacts_check_output_and_feedback(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)

    class DoneProvider:
        def __init__(self) -> None:
            self.prompts: list[str] = []

        def complete(self, task, context):
            del context
            self.prompts.append(task.prompt)
            return ProviderResponse("done", tokens_used=1, done=True)

    provider = DoneProvider()
    runner = VerifiedCodingRunner(
        workspace=workspace,
        provider=provider,
        policy=_policy(),
        sandbox_factory=LocalSandbox,
        checkpoints_dir=tmp_path / "checkpoints",
        verify_commands=[
            VerifyCommand(
                "leak",
                (
                    "python",
                    "-c",
                    "print('token=super-secret-value'); raise SystemExit(1)",
                ),
            )
        ],
        max_attempts=2,
    )
    result = runner.run("Fix calc")
    assert result.status == "failed"
    output = result.attempts[0].checks[0].output
    assert "super-secret-value" not in output
    assert "[REDACTED]" in output
    assert "super-secret-value" not in json.dumps(result.to_dict())
    assert all("super-secret-value" not in prompt for prompt in provider.prompts)
    assert "[REDACTED]" in provider.prompts[1]
