from threading import Event

import pytest

from agi_coding_agent.models import Task
from agi_coding_agent.provider import ProviderResponse
from agi_coding_agent.runtime import BoundedRuntime, RuntimeConfig, RuntimeLimitError


class TwoTurnProvider:
    def __init__(self) -> None:
        self.calls = 0

    def complete(self, task, context):
        del task, context
        self.calls += 1
        return ProviderResponse(f"turn-{self.calls}", tokens_used=2, done=self.calls >= 2)


def test_runtime_honors_turns_and_tokens(workspace) -> None:
    provider = TwoTurnProvider()
    result = BoundedRuntime(RuntimeConfig(max_steps=3, max_tokens=10)).run(
        Task("do work", str(workspace)), provider
    )
    assert result.status == "completed"
    assert result.state.step_count == 2
    assert result.state.tokens_used == 4


def test_runtime_honors_token_budget(workspace) -> None:
    with pytest.raises(RuntimeLimitError):
        BoundedRuntime(RuntimeConfig(max_steps=2, max_tokens=1)).run(
            Task("do work", str(workspace)), TwoTurnProvider()
        )


def test_runtime_cancellation_is_clean(workspace) -> None:
    cancelled = Event()
    cancelled.set()
    result = BoundedRuntime().run(Task("do work", str(workspace)), cancel_event=cancelled)
    assert result.status == "cancelled"


def test_runtime_result_export_redacts_provider_response(workspace) -> None:
    import json

    from agi_coding_agent.runtime import result_to_dict

    class LeakyProvider:
        def complete(self, task, context):
            del task, context
            return ProviderResponse("token=sk-secret-value", tokens_used=1, done=True)

    result = BoundedRuntime().run(Task("do work", str(workspace)), LeakyProvider())
    dumped = json.dumps(result_to_dict(result))
    assert "sk-secret-value" not in dumped
    assert "[REDACTED]" in dumped
