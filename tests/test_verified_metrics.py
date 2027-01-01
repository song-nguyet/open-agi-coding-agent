import subprocess
from pathlib import Path

import pytest

from agi_coding_agent.policy import Policy
from agi_coding_agent.provider import ProviderResponse
from agi_coding_agent.runtime import Pricing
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


class DoneProvider:
    def complete(self, task, context):
        del task, context
        return ProviderResponse("done", tokens_used=5, done=True, input_tokens=2, output_tokens=3)


def _setup(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    return ws


def _policy() -> Policy:
    return Policy(allow_write=True, allow_shell=True, allowed_commands=("python",))


def test_verified_runner_reports_and_enforces_cost(tmp_path: Path) -> None:
    ws = _setup(tmp_path)
    runner = VerifiedCodingRunner(
        workspace=ws,
        provider=DoneProvider(),
        policy=_policy(),
        checkpoints_dir=tmp_path / "cp",
        verify_commands=[VerifyCommand("noop", ("python", "-c", "pass"))],
        sandbox_factory=LocalSandbox,
        pricing=Pricing(1.0, 2.0),
        max_cost_usd=0.001,
        max_context_chars=500,
    )
    result = runner.run("Do work")
    assert result.status == "passed"
    assert result.tokens_used == 5
    assert result.cost_usd == pytest.approx(0.000008)
    assert result.steps == 1
    assert result.attempts[0].cost_usd == pytest.approx(0.000008)
    assert result.attempts[0].tokens_used == 5
    assert result.attempts[0].steps == 1
    assert result.to_dict()["cost_usd"] == pytest.approx(0.000008)


def test_verified_runner_budget_failure_and_validation(tmp_path: Path) -> None:
    ws = _setup(tmp_path)
    runner = VerifiedCodingRunner(
        workspace=ws,
        provider=DoneProvider(),
        policy=_policy(),
        checkpoints_dir=tmp_path / "cp",
        verify_commands=[VerifyCommand("noop", ("python", "-c", "pass"))],
        sandbox_factory=LocalSandbox,
        pricing=Pricing(1.0, 2.0),
        max_cost_usd=0.000001,
        max_attempts=1,
    )
    result = runner.run("Do work")
    assert result.status == "failed"
    assert result.restored is True
    assert result.attempts[0].error == "AgentRunError"
    with pytest.raises(VerifiedRunError):
        VerifiedCodingRunner(
            workspace=ws,
            provider=DoneProvider(),
            policy=_policy(),
            checkpoints_dir=tmp_path / "cp",
            verify_commands=[VerifyCommand("noop", ("python", "-c", "pass"))],
            max_cost_usd=0.1,
        )


def test_verified_runner_enforces_total_retry_cost_cap(tmp_path: Path) -> None:
    ws = _setup(tmp_path)
    runner = VerifiedCodingRunner(
        workspace=ws,
        provider=DoneProvider(),
        policy=_policy(),
        checkpoints_dir=tmp_path / "cp",
        verify_commands=[VerifyCommand("fail", ("python", "-c", "raise SystemExit(1)"))],
        sandbox_factory=LocalSandbox,
        pricing=Pricing(1.0, 2.0),
        max_cost_usd=1.0,
        max_total_cost_usd=0.00001,
        max_attempts=3,
    )
    result = runner.run("Do work")
    assert result.status == "failed"
    assert result.restored is True
    assert len(result.attempts) == 2
    assert result.cost_usd == pytest.approx(0.000016)
    with pytest.raises(VerifiedRunError):
        VerifiedCodingRunner(
            workspace=ws,
            provider=DoneProvider(),
            policy=_policy(),
            checkpoints_dir=tmp_path / "cp",
            verify_commands=[VerifyCommand("noop", ("python", "-c", "pass"))],
            max_total_cost_usd=0.1,
        )
    with pytest.raises(VerifiedRunError):
        VerifiedCodingRunner(
            workspace=ws,
            provider=DoneProvider(),
            policy=_policy(),
            checkpoints_dir=tmp_path / "cp",
            verify_commands=[VerifyCommand("noop", ("python", "-c", "pass"))],
            pricing=Pricing(1.0, 1.0),
            max_total_cost_usd=0.0,
        )


def test_verified_runner_advertises_extended_tools(tmp_path: Path) -> None:
    ws = _setup(tmp_path)

    class ToolProvider:
        def __init__(self) -> None:
            self.tools: tuple[object, ...] = ()

        def complete(self, task, context):
            del task, context
            return ProviderResponse("done", tokens_used=1, done=True)

    provider = ToolProvider()
    runner = VerifiedCodingRunner(
        workspace=ws,
        provider=provider,
        policy=_policy(),
        checkpoints_dir=tmp_path / "cp",
        verify_commands=[VerifyCommand("noop", ("python", "-c", "pass"))],
        sandbox_factory=LocalSandbox,
    )
    assert runner.run("Do work").status == "passed"
    names = {spec.name for spec in provider.tools}  # type: ignore[attr-defined]
    assert {"apply_patch", "delete_file", "find_symbol", "find_imports", "find_references"} <= names


def test_agent_solver_extended_tools_flag(tmp_path: Path) -> None:
    from agi_coding_agent.execution import ExecutionTask, agent_solver

    class ToolProvider:
        def __init__(self) -> None:
            self.tools: tuple[object, ...] = ()

        def complete(self, task, context):
            del task, context
            return ProviderResponse("done", tokens_used=1, done=True)

    provider = ToolProvider()
    solver = agent_solver(provider, policy=Policy(allow_write=True), extended_tools=True)
    solver(ExecutionTask("t", "p", tmp_path, ()), tmp_path)
    names = {spec.name for spec in provider.tools}  # type: ignore[attr-defined]
    assert "apply_patch" in names
    default_provider = ToolProvider()
    default_solver = agent_solver(default_provider, policy=Policy(allow_write=True))
    default_solver(ExecutionTask("t", "p", tmp_path, ()), tmp_path)
    default_names = {spec.name for spec in default_provider.tools}  # type: ignore[attr-defined]
    assert "apply_patch" not in default_names
