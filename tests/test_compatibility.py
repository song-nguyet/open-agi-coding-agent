"""Regression checks for the supported package and offline CLI interfaces."""

import json
from pathlib import Path

import pytest

import agi_coding_agent as api
from agi_coding_agent.cli import main


def test_documented_top_level_imports() -> None:
    supported = {
        "Agent", "AgentResult", "Task", "Settings", "BoundedRuntime", "RuntimeConfig",
        "DryRunProvider", "ProviderResponse", "RepositoryReader", "PatchTool", "FileContent",
        "SearchHit",
    }
    assert supported <= set(api.__all__)
    assert len(api.__all__) == len(set(api.__all__))
    assert all(hasattr(api, name) for name in api.__all__)


@pytest.mark.parametrize("task_id", [None, "example-42"])
def test_task_serializes_public_fields(tmp_path: Path, task_id: str | None) -> None:
    workspace = str(tmp_path)
    task = api.Task("Inspect the workspace", workspace) if task_id is None else api.Task(
        "Inspect the workspace", workspace, task_id
    )
    assert json.loads(json.dumps(task.to_dict())) == {
        "prompt": "Inspect the workspace",
        "workspace": workspace,
        "task_id": task_id or "local-task",
    }


@pytest.mark.parametrize(("command", "expected_status"), [("plan", "planned"), ("run", "completed")])
def test_offline_cli_result_json(command, expected_status, tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("AGI_MODEL_PROVIDER", "dry-run")
    assert main([command, "Inspect the workspace", "--workspace", str(tmp_path), "--json"]) == 0
    output = capsys.readouterr()
    result = json.loads(output.out)
    assert output.err == ""
    assert result["task_id"] == "local-task"
    assert result["status"] == expected_status
    assert isinstance(result["summary"], str)
    assert isinstance(result["step_count"], int)
    assert isinstance(result["tokens_used"], int)
    assert result["cost_usd"] == 0.0
    assert isinstance(result["steps"], list)
    assert all({"step_id", "title", "kind"} <= set(step) for step in result["steps"])
    assert result["events"]
    assert all({"event_type", "message", "timestamp", "metadata"} <= set(event) for event in result["events"])
    assert list(tmp_path.iterdir()) == []
