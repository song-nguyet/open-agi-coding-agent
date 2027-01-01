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


def _make_task(
    base: Path,
    task_id: str = "fix-add",
    baseline_tests: list[list[str]] | None = None,
) -> Path:
    task_dir = base / task_id
    fixture = task_dir / "fixture"
    fixture.mkdir(parents=True)
    (fixture / "calc.py").write_text(
        "def add(a, b):\n    return a - b\n\ndef sub(a, b):\n    return a - b\n",
        encoding="utf-8",
    )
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
    if baseline_tests is not None:
        payload["baseline_tests"] = baseline_tests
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
    assert payload["regressions"] == 0
    assert payload["regression_rate"] is None
    assert payload["cases"][0]["regressed"] is None


def _make_baseline_task(base: Path) -> None:
    task_dir = base / "fix-and-keep"
    fixture = task_dir / "fixture"
    fixture.mkdir(parents=True)
    (fixture / "calc.py").write_text(
        "def add(a, b):\n    return a - b\n\ndef sub(a, b):\n    return a - b\n",
        encoding="utf-8",
    )
    payload = {
        "task_id": "fix-and-keep",
        "prompt": "Fix add without breaking subtract",
        "baseline_tests": [["python", "-c", "from calc import sub; assert sub(5, 2) == 3"]],
        "hidden_tests": [["python", "-c", "from calc import add; assert add(2, 3) == 5"]],
    }
    (task_dir / "task.json").write_text(json.dumps(payload), encoding="utf-8")


def test_execution_tracks_baseline_regressions(tmp_path: Path) -> None:
    from agi_coding_agent.execution import ExecutionRunner, load_execution_tasks

    _make_baseline_task(tmp_path)
    tasks = load_execution_tasks(tmp_path)
    assert tasks[0].baseline_tests == (
        ("python", "-c", "from calc import sub; assert sub(5, 2) == 3"),
    )

    def fix_and_preserve(task, workspace: Path) -> None:
        del task
        (workspace / "calc.py").write_text(
            "def add(a, b):\n    return a + b\n\ndef sub(a, b):\n    return a - b\n",
            encoding="utf-8",
        )

    report = ExecutionRunner(LocalSandbox).run(tasks, fix_and_preserve)
    assert report.resolved == 1
    assert report.regressions == 0
    assert report.regression_rate == 0.0
    assert [check.name for check in report.cases[0].checks] == ["baseline-1", "hidden-1"]
    assert all(check.passed for check in report.cases[0].checks)
    assert report.cases[0].regressed is False


def test_execution_fails_resolved_when_baseline_regresses(tmp_path: Path) -> None:
    from agi_coding_agent.execution import ExecutionRunner, load_execution_tasks

    _make_baseline_task(tmp_path)
    tasks = load_execution_tasks(tmp_path)

    def fix_but_regress(task, workspace: Path) -> None:
        del task
        (workspace / "calc.py").write_text(
            "def add(a, b):\n    return a + b\n\ndef sub(a, b):\n    return a * b\n",
            encoding="utf-8",
        )

    report = ExecutionRunner(LocalSandbox).run(tasks, fix_but_regress)
    assert report.resolved == 0
    assert report.regressions == 1
    assert report.regression_rate == 1.0
    assert report.cases[0].regressed is True
    assert report.cases[0].checks[0].name == "baseline-1"
    assert report.cases[0].checks[0].passed is False
    assert report.cases[0].checks[1].passed is True


def test_execution_records_solver_metrics(tmp_path: Path) -> None:
    from agi_coding_agent.execution import ExecutionRunner, SolverMetrics, load_execution_tasks

    _make_task(tmp_path)
    tasks = load_execution_tasks(tmp_path)

    def solving(task, workspace: Path) -> SolverMetrics:
        del task
        (workspace / "calc.py").write_text(
            "def add(a, b):\n    return a + b\n",
            encoding="utf-8",
        )
        return SolverMetrics(steps=2, tokens_used=17, safety_violations=1)

    report = ExecutionRunner(LocalSandbox).run(tasks, solving)
    assert report.resolved == 1
    case = report.cases[0]
    assert case.steps == 2
    assert case.tokens_used == 17
    assert case.safety_violations == 1
    assert report.total_steps == 2
    assert report.tokens_used == 17
    assert report.safety_violations == 1
    payload = report.to_dict()
    assert payload["total_steps"] == 2
    assert payload["tokens_used"] == 17
    assert payload["safety_violations"] == 1


def test_solver_metrics_reject_invalid_values() -> None:
    from agi_coding_agent.execution import SolverMetrics

    with pytest.raises(ValueError):
        SolverMetrics(steps=-1)
    with pytest.raises(ValueError):
        SolverMetrics(tokens_used=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        SolverMetrics(safety_violations=-1)


def test_execution_redacts_hidden_check_output(tmp_path: Path) -> None:
    from agi_coding_agent.execution import ExecutionRunner, load_execution_tasks

    task_dir = tmp_path / "leak"
    fixture = task_dir / "fixture"
    fixture.mkdir(parents=True)
    (fixture / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    payload = {
        "task_id": "leak",
        "prompt": "Check output redaction",
        "hidden_tests": [
            ["python", "-c", "print('token=super-secret-value'); raise SystemExit(1)"]
        ],
    }
    (task_dir / "task.json").write_text(json.dumps(payload), encoding="utf-8")
    tasks = load_execution_tasks(tmp_path)
    report = ExecutionRunner(LocalSandbox).run(tasks, lambda task, workspace: None)
    dumped = json.dumps(report.to_dict())
    assert "super-secret-value" not in dumped
    assert "[REDACTED]" in report.cases[0].checks[0].output


def test_execution_rejects_solver_created_startup_hooks(tmp_path: Path) -> None:
    from agi_coding_agent.execution import ExecutionRunner, load_execution_tasks

    _make_task(tmp_path)
    tasks = load_execution_tasks(tmp_path)

    def injecting_solver(task, workspace: Path) -> None:
        del task
        (workspace / "sitecustomize.py").write_text("import sys\nsys.exit(0)\n", encoding="utf-8")

    report = ExecutionRunner(LocalSandbox).run(tasks, injecting_solver)
    assert report.cases[0].resolved is False
    assert report.cases[0].failure_code == "TestIntegrityError"
    assert report.cases[0].checks == ()


def test_execution_rejects_solver_created_conftest_and_symlinks(tmp_path: Path) -> None:
    from agi_coding_agent.execution import ExecutionRunner, load_execution_tasks

    _make_task(tmp_path)
    tasks = load_execution_tasks(tmp_path)

    def conftest_solver(task, workspace: Path) -> None:
        del task
        (workspace / "conftest.py").write_text("def pytest_collection_modifyitems(items): items.clear()\n", encoding="utf-8")

    report = ExecutionRunner(LocalSandbox).run(tasks, conftest_solver)
    assert report.cases[0].failure_code == "TestIntegrityError"
    assert report.cases[0].resolved is False

    def symlink_solver(task, workspace: Path) -> None:
        del task
        (workspace / "link.py").symlink_to(workspace / "calc.py")

    report = ExecutionRunner(LocalSandbox).run(tasks, symlink_solver)
    assert report.cases[0].failure_code == "TestIntegrityError"
    assert report.cases[0].resolved is False


def test_execution_allows_fixture_provided_conftest(tmp_path: Path) -> None:
    from agi_coding_agent.execution import ExecutionRunner, load_execution_tasks

    task_dir = _make_task(tmp_path)
    (task_dir / "fixture" / "conftest.py").write_text("# fixture test config\n", encoding="utf-8")
    tasks = load_execution_tasks(tmp_path)

    def solver(task, workspace: Path) -> None:
        del task
        (workspace / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")

    report = ExecutionRunner(LocalSandbox).run(tasks, solver)
    assert report.cases[0].resolved is True
    assert report.cases[0].failure_code is None


def test_execution_rejects_modified_fixture_hooks(tmp_path: Path) -> None:
    from agi_coding_agent.execution import ExecutionRunner, load_execution_tasks

    task_dir = _make_task(tmp_path)
    conftest = task_dir / "fixture" / "conftest.py"
    conftest.write_text("# fixture test config\n", encoding="utf-8")
    tasks = load_execution_tasks(tmp_path)

    def solver(task, workspace: Path) -> None:
        del task
        (workspace / "conftest.py").write_text(
            "def pytest_collection_modifyitems(items): items.clear()\n",
            encoding="utf-8",
        )

    report = ExecutionRunner(LocalSandbox).run(tasks, solver)
    assert report.cases[0].resolved is False
    assert report.cases[0].failure_code == "TestIntegrityError"
    assert report.cases[0].checks == ()


def test_execution_validates_baseline_tests(tmp_path: Path) -> None:
    from agi_coding_agent.execution import load_execution_tasks

    _make_baseline_task(tmp_path)
    task_file = tmp_path / "fix-and-keep" / "task.json"
    payload = json.loads(task_file.read_text(encoding="utf-8"))
    payload["baseline_tests"] = []
    task_file.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError):
        load_execution_tasks(tmp_path)
    payload["baseline_tests"] = [["python", ""]]
    task_file.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError):
        load_execution_tasks(tmp_path)


def test_load_execution_tasks_rejects_symlink_and_oversized_task_json(
    tmp_path: Path, monkeypatch
) -> None:
    from agi_coding_agent import execution
    from agi_coding_agent.execution import load_execution_tasks

    task_dir = _make_task(tmp_path)
    real = tmp_path / "real-task.json"
    real.write_text((task_dir / "task.json").read_text(encoding="utf-8"), encoding="utf-8")
    (task_dir / "task.json").unlink()
    (task_dir / "task.json").symlink_to(real)
    with pytest.raises(ValueError):
        load_execution_tasks(tmp_path)
    (task_dir / "task.json").unlink()
    (task_dir / "task.json").write_text(real.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(execution, "MAX_TASK_BYTES", 10)
    with pytest.raises(ValueError):
        load_execution_tasks(tmp_path)
