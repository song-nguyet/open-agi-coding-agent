import json

import pytest

from agi_coding_agent.models import Task
from agi_coding_agent.provider import (
    OpenAICompatibleProvider,
    Pricing,
    ProviderResponse,
)
from agi_coding_agent.runtime import BoundedRuntime, RuntimeConfig, RuntimeLimitError


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class OneTurnProvider:
    def __init__(self, response: ProviderResponse) -> None:
        self.response = response

    def complete(self, task, context):
        del task, context
        return self.response


def test_pricing_validates_and_calculates_cost() -> None:
    pricing = Pricing(input_per_million=2.0, output_per_million=8.0)
    assert pricing.cost(1_000_000, 500_000) == 6.0
    assert pricing.cost(0, 0) == 0.0
    with pytest.raises(ValueError):
        Pricing(-1.0, 1.0)
    with pytest.raises(ValueError):
        Pricing(1.0, -1.0)
    with pytest.raises(ValueError):
        Pricing(float("nan"), 1.0)
    with pytest.raises(ValueError):
        Pricing(True, 1.0)  # type: ignore[arg-type]


def test_openai_provider_parses_split_usage_and_totals(monkeypatch) -> None:
    captured = {}

    def fake_urlopen(req, timeout):
        del timeout
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return FakeResponse(
            {
                "choices": [{"message": {"content": "done"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            }
        )

    monkeypatch.setattr("agi_coding_agent.provider.request.urlopen", fake_urlopen)
    provider = OpenAICompatibleProvider("http://localhost:8000/v1", "m")
    response = provider.complete(Task("x", "."), "")
    assert response.tokens_used == 15
    assert response.input_tokens == 10
    assert response.output_tokens == 5

    monkeypatch.setattr(
        "agi_coding_agent.provider.request.urlopen",
        lambda req, timeout: FakeResponse(
            {
                "choices": [{"message": {"content": "done"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 3},
            }
        ),
    )
    fallback = provider.complete(Task("x", "."), "")
    assert fallback.tokens_used == 7
    assert fallback.input_tokens == 4
    assert fallback.output_tokens == 3


def test_runtime_enforces_cost_budget_before_exceeding(workspace) -> None:
    provider = OneTurnProvider(
        ProviderResponse("ok", tokens_used=15, done=True, input_tokens=10, output_tokens=5)
    )
    pricing = Pricing(input_per_million=10.0, output_per_million=10.0)
    with pytest.raises(RuntimeLimitError):
        BoundedRuntime(
            RuntimeConfig(max_steps=2, max_tokens=100, max_cost_usd=0.0001, pricing=pricing)
        ).run(Task("x", str(workspace)), provider)

    allowed = BoundedRuntime(
        RuntimeConfig(max_steps=2, max_tokens=100, max_cost_usd=0.00015, pricing=pricing)
    ).run(Task("x", str(workspace)), provider)
    assert allowed.status == "completed"
    assert allowed.state.cost_usd == pytest.approx(0.00015)


def test_runtime_without_pricing_keeps_legacy_token_only_behavior(workspace) -> None:
    provider = OneTurnProvider(ProviderResponse("ok", tokens_used=2, done=True))
    result = BoundedRuntime(
        RuntimeConfig(max_steps=2, max_tokens=10, max_cost_usd=0.0)
    ).run(Task("x", str(workspace)), provider)
    assert result.status == "completed"
    assert result.state.cost_usd == 0.0
