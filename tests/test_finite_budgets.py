from pathlib import Path

import pytest

from agi_coding_agent.agent import Agent
from agi_coding_agent.multi_agent import WorkflowBudget
from agi_coding_agent.policy import Policy
from agi_coding_agent.provider import (
    AnthropicProvider,
    GeminiProvider,
    OpenAICompatibleProvider,
    ProviderResponse,
)
from agi_coding_agent.roles import ProviderRoleRunner, RoleRunnerError
from agi_coding_agent.runtime import Pricing, RuntimeConfig
from agi_coding_agent.tools import WorkspaceTools
from agi_coding_agent.verified_runner import (
    VerifiedCodingRunner,
    VerifiedRunError,
    VerifyCommand,
)

NONFINITE = (float("nan"), float("inf"), float("-inf"))


class DummyProvider:
    def complete(self, task, context):
        del task, context
        return ProviderResponse("done", tokens_used=1, done=True)


def test_runtime_agent_and_workflow_reject_nonfinite_timeouts() -> None:
    for bad in NONFINITE:
        with pytest.raises(ValueError):
            RuntimeConfig(timeout_seconds=bad)
        with pytest.raises(ValueError):
            Agent(timeout_seconds=bad)
        with pytest.raises(ValueError):
            WorkflowBudget(timeout_seconds=bad)


def test_providers_reject_nonfinite_timeouts() -> None:
    for bad in NONFINITE:
        with pytest.raises(ValueError):
            OpenAICompatibleProvider("https://example.com/v1", "model", timeout_seconds=bad)
        with pytest.raises(ValueError):
            AnthropicProvider("key", "model", timeout_seconds=bad)
        with pytest.raises(ValueError):
            GeminiProvider("key", "model", timeout_seconds=bad)


def test_workspace_tools_reject_nonfinite_timeouts(tmp_path: Path) -> None:
    tools = WorkspaceTools(tmp_path, Policy(allow_shell=True))
    for bad in NONFINITE:
        with pytest.raises(ValueError):
            tools.run_shell(["python", "-c", "pass"], timeout_seconds=bad)


def test_role_runner_rejects_nonfinite_timeouts_and_budgets() -> None:
    provider = DummyProvider()
    pricing = Pricing(1.0, 1.0)
    for bad in NONFINITE:
        with pytest.raises(RoleRunnerError):
            ProviderRoleRunner(provider, timeout_seconds=bad)
        with pytest.raises(RoleRunnerError):
            ProviderRoleRunner(provider, pricing=pricing, max_cost_usd=bad)
        with pytest.raises(RoleRunnerError):
            ProviderRoleRunner(provider, pricing=pricing, max_total_cost_usd=bad)


def test_verified_runner_rejects_nonfinite_timeouts_and_budgets(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    provider = DummyProvider()
    pricing = Pricing(1.0, 1.0)
    for bad in NONFINITE:
        with pytest.raises(VerifiedRunError):
            VerifiedCodingRunner(
                workspace=workspace,
                provider=provider,
                policy=Policy(allow_write=True, allow_shell=True),
                checkpoints_dir=tmp_path / "cp",
                verify_commands=[VerifyCommand("noop", ("python", "-c", "pass"))],
                timeout_seconds=bad,
            )
        with pytest.raises(VerifiedRunError):
            VerifiedCodingRunner(
                workspace=workspace,
                provider=provider,
                policy=Policy(allow_write=True, allow_shell=True),
                checkpoints_dir=tmp_path / "cp",
                verify_commands=[VerifyCommand("noop", ("python", "-c", "pass"))],
                check_timeout_seconds=bad,
            )
        with pytest.raises(VerifiedRunError):
            VerifiedCodingRunner(
                workspace=workspace,
                provider=provider,
                policy=Policy(allow_write=True, allow_shell=True),
                checkpoints_dir=tmp_path / "cp",
                verify_commands=[VerifyCommand("noop", ("python", "-c", "pass"))],
                pricing=pricing,
                max_cost_usd=bad,
            )
        with pytest.raises(VerifiedRunError):
            VerifiedCodingRunner(
                workspace=workspace,
                provider=provider,
                policy=Policy(allow_write=True, allow_shell=True),
                checkpoints_dir=tmp_path / "cp",
                verify_commands=[VerifyCommand("noop", ("python", "-c", "pass"))],
                pricing=pricing,
                max_total_cost_usd=bad,
            )
