import json
from pathlib import Path

import pytest

from agi_coding_agent.agent import Agent
from agi_coding_agent.cli import main
from agi_coding_agent.models import Task
from agi_coding_agent.policy import Policy
from agi_coding_agent.provider import ProviderResponse
from agi_coding_agent.registry import ToolCall
from agi_coding_agent.runtime import BoundedRuntime, Pricing, RuntimeConfig


class CapturingProvider:
    def __init__(self, responses) -> None:
        self.responses = list(responses)
        self.contexts: list[str] = []

    def complete(self, task, context):
        del task
        self.contexts.append(context)
        return self.responses.pop(0)


def test_runtime_bounds_context_window_and_keeps_latest(workspace) -> None:
    provider = CapturingProvider(
        [
            ProviderResponse("A" * 200, tokens_used=1, done=False),
            ProviderResponse("latest-tail", tokens_used=1, done=True),
        ]
    )
    result = BoundedRuntime(RuntimeConfig(max_steps=3, max_tokens=10, max_context_chars=80)).run(
        Task("do work", str(workspace)), provider
    )
    assert result.status == "completed"
    assert len(provider.contexts[1]) <= 80
    assert "earlier context omitted" in provider.contexts[1]
    assert "latest-tail" in result.state.context
    assert len(result.state.context) <= 80


def test_runtime_bounds_tool_observation_context(workspace: Path) -> None:
    (workspace / "big.txt").write_text("X" * 500, encoding="utf-8")

    class ToolProvider:
        def __init__(self) -> None:
            self.calls = 0
            self.contexts: list[str] = []

        def complete(self, task, context):
            del task
            self.contexts.append(context)
            self.calls += 1
            if self.calls == 1:
                return ProviderResponse(
                    "",
                    tokens_used=1,
                    done=False,
                    tool_calls=(ToolCall("c1", "read_file", {"path": "big.txt"}),),
                )
            return ProviderResponse("done", tokens_used=1, done=True)

    from agi_coding_agent.coding_tools import workspace_registry
    from agi_coding_agent.tools import WorkspaceTools

    provider = ToolProvider()
    registry = workspace_registry(WorkspaceTools(workspace, Policy()))
    result = BoundedRuntime(RuntimeConfig(max_steps=3, max_tokens=10, max_context_chars=100)).run(
        Task("read", str(workspace)), provider, tools=registry, policy=Policy()
    )
    assert result.status == "completed"
    assert len(provider.contexts[1]) <= 100
    assert len(result.state.context) <= 100


def test_runtime_config_rejects_invalid_context_budget() -> None:
    with pytest.raises(ValueError):
        RuntimeConfig(max_context_chars=0)
    with pytest.raises(ValueError):
        RuntimeConfig(max_context_chars=-5)


def test_agent_result_reports_steps_tokens_and_cost(workspace) -> None:
    provider = CapturingProvider(
        [ProviderResponse("ok", tokens_used=5, done=True, input_tokens=2, output_tokens=3)]
    )
    agent = Agent(
        max_steps=2,
        max_tokens=20,
        timeout_seconds=30.0,
        max_context_chars=100,
        pricing=Pricing(1.0, 2.0),
        max_cost_usd=1.0,
    )
    result = agent.run(Task("do", str(workspace)), provider=provider)
    assert result.status == "completed"
    assert result.step_count == 1
    assert result.tokens_used == 5
    assert result.cost_usd == pytest.approx(0.000008)
    payload = result.to_dict()
    assert payload["cost_usd"] == pytest.approx(0.000008)
    assert payload["tokens_used"] == 5


def test_agent_result_enforces_cost_budget_as_failed(workspace) -> None:
    provider = CapturingProvider(
        [ProviderResponse("ok", tokens_used=5, done=True, input_tokens=2, output_tokens=3)]
    )
    agent = Agent(
        max_steps=2,
        max_tokens=20,
        timeout_seconds=30.0,
        pricing=Pricing(1.0, 2.0),
        max_cost_usd=0.000001,
    )
    result = agent.run(Task("do", str(workspace)), provider=provider)
    assert result.status == "failed"
    assert "exceeded cost budget" not in result.summary


def test_cli_run_pricing_and_context_flags(capsys, workspace, monkeypatch) -> None:
    class FakeProvider:
        def complete(self, task, context):
            del task, context
            return ProviderResponse("ok", tokens_used=5, done=True, input_tokens=2, output_tokens=3)

    monkeypatch.setenv("AGI_MODEL_PROVIDER", "openai-compatible")
    monkeypatch.setattr("agi_coding_agent.cli.create_provider_from_env", lambda *a, **k: FakeProvider())
    exit_code = main(
        [
            "run",
            "Do work",
            "--workspace",
            str(workspace),
            "--json",
            "--max-context-chars",
            "500",
            "--max-cost-usd",
            "0.001",
            "--price-input-per-million",
            "1",
            "--price-output-per-million",
            "2",
        ]
    )
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "completed"
    assert payload["cost_usd"] == pytest.approx(0.000008)
    assert payload["tokens_used"] == 5

    exit_code = main(
        [
            "run",
            "Do work",
            "--workspace",
            str(workspace),
            "--max-cost-usd",
            "0.001",
        ]
    )
    assert exit_code == 2
    assert "price" in capsys.readouterr().err.lower()
