from agi_coding_agent.agent import Agent
from agi_coding_agent.models import Task


def test_plan_is_deterministic_and_no_side_effects(workspace) -> None:
    result = Agent(max_steps=3).plan(Task("Fix the failing test", str(workspace)))
    assert result.status == "planned"
    assert len(result.steps) == 3
    assert "no files" in result.summary
    assert list(workspace.iterdir()) == []


def test_agent_run_records_step_and_token_usage(workspace) -> None:
    from agi_coding_agent.provider import ProviderResponse

    class TwoTurnProvider:
        def __init__(self) -> None:
            self.calls = 0

        def complete(self, task, context):
            del task, context
            self.calls += 1
            return ProviderResponse(f"turn-{self.calls}", tokens_used=2, done=self.calls == 2)

    result = Agent(max_steps=3, max_tokens=10).run(
        Task("Do work", str(workspace)), TwoTurnProvider()
    )
    assert result.status == "completed"
    assert result.step_count == 2
    assert result.tokens_used == 4
    payload = result.to_dict()
    assert payload["step_count"] == 2
    assert payload["tokens_used"] == 4


def test_agent_redacts_secret_in_completed_provider_response(workspace) -> None:
    import json

    from agi_coding_agent.provider import ProviderResponse

    class LeakyProvider:
        def complete(self, task, context):
            del task, context
            return ProviderResponse(
                "found api_key=sk-secret-value and ghp_" + "U" * 30,
                tokens_used=1,
                done=True,
            )

    result = Agent().run(Task("Do work", str(workspace)), LeakyProvider())
    assert result.status == "completed"
    dumped = json.dumps(result.to_dict())
    assert "sk-secret-value" not in dumped
    assert "U" * 30 not in dumped
    assert "[REDACTED]" in result.summary
