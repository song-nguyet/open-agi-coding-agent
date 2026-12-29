import json

import pytest

from agi_coding_agent.models import Task
from agi_coding_agent.provider import OpenAICompatibleProvider, ProviderResponse
from agi_coding_agent.runtime import BoundedRuntime, Pricing, RuntimeConfig, RuntimeLimitError


class TokenProvider:
    def __init__(self, tokens_used: int = 10, input_tokens: int = 4, output_tokens: int = 6) -> None:
        self.tokens_used = tokens_used
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.calls = 0

    def complete(self, task, context):
        del task, context
        self.calls += 1
        return ProviderResponse(
            "done",
            tokens_used=self.tokens_used,
            done=True,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
        )


def test_pricing_validation() -> None:
    pricing = Pricing(1.0, 2.0)
    assert pricing.input_per_million == 1.0
    with pytest.raises(ValueError):
        Pricing(-1.0, 2.0)
    with pytest.raises(ValueError):
        Pricing(1.0, -2.0)
    with pytest.raises(ValueError):
        Pricing(True, 2.0)  # type: ignore[arg-type]


def test_runtime_accumulates_cost_from_provider_token_split(workspace) -> None:
    result = BoundedRuntime(RuntimeConfig(max_steps=2, max_tokens=100, pricing=Pricing(1.0, 2.0))).run(
        Task("do work", str(workspace)), TokenProvider()
    )
    assert result.state.cost_usd == pytest.approx(0.000016)
    assert result.state.tokens_used == 10


def test_runtime_enforces_cost_budget_before_adding_turn(workspace) -> None:
    provider = TokenProvider()
    with pytest.raises(RuntimeLimitError):
        BoundedRuntime(
            RuntimeConfig(
                max_steps=2,
                max_tokens=100,
                pricing=Pricing(1.0, 2.0),
                max_cost_usd=0.00001,
            )
        ).run(Task("do work", str(workspace)), provider)
    assert provider.calls == 1


def test_runtime_rejects_cost_budget_without_pricing(workspace) -> None:
    with pytest.raises(ValueError):
        RuntimeConfig(max_cost_usd=0.1)
    with pytest.raises(ValueError):
        RuntimeConfig(pricing=Pricing(1.0, 2.0), max_cost_usd=0.0)
    result = BoundedRuntime().run(Task("do work", str(workspace)), TokenProvider())
    assert result.state.cost_usd == 0.0


def test_openai_provider_reports_input_output_token_split(monkeypatch) -> None:
    class FakeResponse:
        def read(self) -> bytes:
            return json.dumps(
                {
                    "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 4, "completion_tokens": 6, "total_tokens": 10},
                }
            ).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(
        "agi_coding_agent.provider.request.urlopen",
        lambda req, timeout: FakeResponse(),
    )
    response = OpenAICompatibleProvider("http://localhost:8000/v1", "m").complete(
        Task("x", "."), ""
    )
    assert response.tokens_used == 10
    assert response.input_tokens == 4
    assert response.output_tokens == 6
