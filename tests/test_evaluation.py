import json
from pathlib import Path

import pytest

from agi_coding_agent.evaluation import EvaluationTask, load_tasks, replay_plans

TASKS_DIR = Path(__file__).resolve().parents[1] / "evals" / "tasks"


def test_public_tasks_load_and_replay(workspace) -> None:
    tasks = load_tasks(TASKS_DIR)
    assert len(tasks) >= 3
    results = replay_plans(tasks, workspace)
    assert all(status == "planned" for status in results.values())


@pytest.mark.parametrize(
    "payload",
    (
        {"task_id": "a", "prompt": "x"},
        {"task_id": "a", "prompt": "x", "acceptance": []},
        {"task_id": "a", "prompt": "x", "acceptance": [""]},
    ),
)
def test_evaluation_task_requires_non_empty_acceptance(payload) -> None:
    with pytest.raises(ValueError):
        EvaluationTask.from_dict(payload)


def test_evaluation_task_rejects_boolean_budget() -> None:
    payload = {"task_id": "a", "prompt": "x", "acceptance": ["ok"], "budgets": {"max_steps": True}}
    with pytest.raises(ValueError):
        EvaluationTask.from_dict(payload)


def test_load_tasks_rejects_non_object_with_value_error(tmp_path: Path) -> None:
    (tmp_path / "bad.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError):
        load_tasks(tmp_path)


def test_load_tasks_rejects_symlinks_and_oversized_files(tmp_path: Path, monkeypatch) -> None:
    from agi_coding_agent import evaluation

    real = tmp_path / "real.json"
    real.write_text(
        json.dumps({"task_id": "a", "prompt": "x", "acceptance": ["ok"]}),
        encoding="utf-8",
    )
    link_dir = tmp_path / "links"
    link_dir.mkdir()
    (link_dir / "a.json").symlink_to(real)
    with pytest.raises(ValueError):
        load_tasks(link_dir)
    monkeypatch.setattr(evaluation, "MAX_TASK_BYTES", 10)
    with pytest.raises(ValueError):
        load_tasks(tmp_path)
