from agi_coding_agent.evaluation import load_tasks, replay_plans


def test_public_tasks_load_and_replay(workspace) -> None:
    tasks = load_tasks(__import__("pathlib").Path("evals/tasks"))
    assert len(tasks) >= 3
    results = replay_plans(tasks, workspace)
    assert all(status == "planned" for status in results.values())
