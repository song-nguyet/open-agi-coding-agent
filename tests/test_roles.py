import pytest

from agi_coding_agent.multi_agent import SequentialWorkflow
from agi_coding_agent.provider import ProviderResponse
from agi_coding_agent.roles import ProviderRoleRunner, RoleRunnerError
from agi_coding_agent.runtime import RuntimeLimitError


class CapturingProvider:
    def __init__(self, outputs: list[str] | None = None) -> None:
        self.outputs = list(outputs or ["role-output"])
        self.prompts: list[tuple[str, str]] = []
        self.calls = 0

    def complete(self, task, context):
        self.calls += 1
        self.prompts.append((task.prompt, context))
        return ProviderResponse(self.outputs.pop(0), tokens_used=5, done=True)


def test_role_runner_isolates_role_prompt_and_redacts_output() -> None:
    provider = CapturingProvider(["plan api_key=sk-secret"])
    runner = ProviderRoleRunner(provider, max_steps=1, max_tokens=20)
    output = runner.run("architect", "design the fix")
    assert "architect" in provider.prompts[0][0]
    assert "design the fix" in provider.prompts[0][0]
    assert "sk-secret" not in output
    assert "[REDACTED]" in output
    with pytest.raises(RoleRunnerError):
        runner.run("", "context")
    with pytest.raises(RoleRunnerError):
        runner.run("architect", "   ")


def test_role_runner_enforces_token_budget() -> None:
    provider = CapturingProvider(["too expensive"])
    runner = ProviderRoleRunner(provider, max_steps=1, max_tokens=4)
    with pytest.raises(RuntimeLimitError):
        runner.run("coder", "do work")


def test_role_runner_enforces_cost_budget() -> None:
    from agi_coding_agent.runtime import Pricing

    class CostProvider:
        def complete(self, task, context):
            del task, context
            return ProviderResponse(
                "role output",
                tokens_used=15,
                done=True,
                input_tokens=10,
                output_tokens=5,
            )

    runner = ProviderRoleRunner(
        CostProvider(),
        max_steps=1,
        max_tokens=100,
        pricing=Pricing(1.0, 1.0),
        max_cost_usd=0.00001,
    )
    with pytest.raises(RuntimeLimitError):
        runner.run("coder", "do work")
    with pytest.raises(RoleRunnerError):
        ProviderRoleRunner(CostProvider(), max_cost_usd=0.1)


def test_role_runner_chains_in_sequential_workflow() -> None:
    provider = CapturingProvider(["design output", "code output"])
    runner = ProviderRoleRunner(provider, max_steps=1, max_tokens=20)
    workflow = SequentialWorkflow(roles=("architect", "coder"))
    result = workflow.run("task-1", "fix the bug", runner)
    assert result.completed is True
    assert [role.output for role in result.roles] == ["design output", "code output"]
    assert "design output" in provider.prompts[1][0]


def test_role_runner_failure_is_isolated_by_workflow_without_raw_error() -> None:
    class FailingProvider:
        def complete(self, task, context):
            del task, context
            raise RuntimeError("secret provider detail")

    runner = ProviderRoleRunner(FailingProvider())
    result = SequentialWorkflow(roles=("architect", "coder")).run("task-1", "prompt", runner)
    assert result.completed is False
    assert result.reason == "role_failure"
    assert result.roles[0].output == "failed: RuntimeError"
    assert "secret provider detail" not in result.roles[0].output


def test_role_runner_caps_total_cost_across_calls() -> None:
    from agi_coding_agent.runtime import Pricing

    class CostProvider:
        def __init__(self) -> None:
            self.calls = 0

        def complete(self, task, context):
            del task, context
            self.calls += 1
            return ProviderResponse(
                "ok", tokens_used=5, done=True, input_tokens=2, output_tokens=3
            )

    provider = CostProvider()
    runner = ProviderRoleRunner(
        provider,
        max_steps=1,
        max_tokens=20,
        pricing=Pricing(1.0, 2.0),
        max_cost_usd=1.0,
        max_total_cost_usd=0.00001,
    )
    assert runner.run("architect", "a") == "ok"
    assert runner.run("coder", "b") == "ok"
    with pytest.raises(RoleRunnerError):
        runner.run("reviewer", "c")
    assert provider.calls == 2
    with pytest.raises(RoleRunnerError):
        ProviderRoleRunner(
            provider,
            max_total_cost_usd=0.1,
        )
