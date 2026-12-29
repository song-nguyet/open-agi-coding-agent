import json
import subprocess
from pathlib import Path

import pytest

from agi_coding_agent.sandbox import SandboxResult


class LocalSandbox:
    """Test double that runs commands in the workspace without Docker."""

    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace
        self.calls: list[list[str]] = []

    def run(self, argv: list[str]) -> SandboxResult:
        self.calls.append(argv)
        completed = subprocess.run(
            argv,
            cwd=self.workspace,
            capture_output=True,
            text=True,
            check=False,
        )
        return SandboxResult(completed.returncode, completed.stdout + completed.stderr, False)


def _make_task(base: Path, task_id: str = "fix-add") -> Path:
    task_dir = base / task_id
    fixture = task_dir / "fixture"
    fixture.mkdir(parents=True)
    (fixture / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    hidden = task_dir / "hidden"
    hidden.mkdir()
    (hidden / "test_hidden.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )
    payload = {
        "task_id": task_id,
        "prompt": "Fix the add function and run the hidden tests",
        "hidden_tests": [["python", "-c", "import calc; assert calc.add(2, 3) == 5"]],
    }
    (task_dir / "task.json").write_text(json.dumps(payload), encoding="utf-8")
    return task_dir


def test_execution_loads_and_resolves_task(tmp_path: Path) -> None:
    from agi_coding_agent.execution import ExecutionRunner, load_execution_tasks

    task_dir = _make_task(tmp_path)
    tasks = load_execution_tasks(task_dir.parent)
    assert len(tasks) == 1
    assert tasks[0].task_id == "fix-add"
    assert tasks[0].hidden_files == task_dir / "hidden"

    seen_hidden_during_solve = []

    def solver(task, workspace: Path) -> None:
        assert task.task_id == "fix-add"
        seen_hidden_during_solve.append((workspace / "test_hidden.py").exists())
        (workspace / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")

    report = ExecutionRunner(LocalSandbox).run(tasks, solver)
    assert seen_hidden_during_solve == [False]
    assert report.evaluation_mode == "execution"
    assert report.total == 1
    assert report.resolved == 1
    assert report.resolve_rate == 1.0
    assert report.cases[0].checks[0].passed is True


def test_execution_reports_unresolved_and_keeps_running(tmp_path: Path) -> None:
    from agi_coding_agent.execution import ExecutionRunner, load_execution_tasks

    _make_task(tmp_path)
    tasks = load_execution_tasks(tmp_path)

    def noop_solver(task, workspace: Path) -> None:
        del task, workspace

    report = ExecutionRunner(LocalSandbox).run(tasks, noop_solver)
    assert report.resolved == 0
    assert report.failed == 1
    assert report.resolve_rate == 0.0
    assert report.cases[0].checks[0].passed is False


def test_execution_catches_solver_failure_without_leaking_message(tmp_path: Path) -> None:
    from agi_coding_agent.execution import ExecutionRunner, load_execution_tasks

    _make_task(tmp_path)
    tasks = load_execution_tasks(tmp_path)
    calls = []

    def factory(workspace: Path) -> LocalSandbox:
        sandbox = LocalSandbox(workspace)
        calls.append(sandbox)
        return sandbox

    def broken_solver(task, workspace: Path) -> None:
        raise RuntimeError("secret token abc")

    report = ExecutionRunner(factory).run(tasks, broken_solver)
    assert report.failed == 1
    assert report.cases[0].failure_code == "RuntimeError"
    assert "secret token" not in json.dumps(report.to_dict())
    assert calls == []


def test_execution_validates_task_payload(tmp_path: Path) -> None:
    from agi_coding_agent.execution import load_execution_tasks

    task_dir = _make_task(tmp_path)
    payload = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    payload["hidden_tests"] = []
    (task_dir / "task.json").write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError):
        load_execution_tasks(tmp_path)

    payload["hidden_tests"] = [["python", ""]]
    (task_dir / "task.json").write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError):
        load_execution_tasks(tmp_path)


def test_execution_rejects_duplicate_tasks(tmp_path: Path) -> None:
    from agi_coding_agent.execution import ExecutionRunner, ExecutionTask

    task = ExecutionTask("dup", "prompt", tmp_path, (("python", "-c", "pass"),))
    with pytest.raises(ValueError):
        ExecutionRunner(LocalSandbox).run((task, task), lambda t, w: None)


def test_execution_export_is_deterministic(tmp_path: Path) -> None:
    from agi_coding_agent.execution import ExecutionRunner, load_execution_tasks

    _make_task(tmp_path)
    tasks = load_execution_tasks(tmp_path)
    report = ExecutionRunner(LocalSandbox).run(tasks, lambda t, w: None)
    out = tmp_path / "report.json"
    ExecutionRunner.export(report, out)
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["evaluation_mode"] == "execution"
    assert payload["total"] == 1
