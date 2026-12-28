from agi_coding_agent.agent import Agent
from agi_coding_agent.models import Task


def test_plan_is_deterministic_and_no_side_effects(workspace) -> None:
    result = Agent(max_steps=3).plan(Task("Fix the failing test", str(workspace)))
    assert result.status == "planned"
    assert len(result.steps) == 3
    assert "no files" in result.summary
    assert list(workspace.iterdir()) == []
