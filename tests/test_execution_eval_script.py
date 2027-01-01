import json
import sys
from pathlib import Path


def test_run_execution_eval_passes_trace_sink(tmp_path: Path, monkeypatch, capsys) -> None:
    from agi_coding_agent.execution import ExecutionReport, ExecutionTask
    from scripts import run_execution_eval

    task = ExecutionTask("t", "prompt", tmp_path, (("python", "-c", "pass"),))
    trace = tmp_path / "trace.jsonl"
    output = tmp_path / "report.json"
    seen: dict[str, object] = {}

    class FakeRunner:
        def __init__(self, sandbox_factory) -> None:
            self.sandbox_factory = sandbox_factory

        def run(self, tasks, solver):
            del tasks, solver
            return ExecutionReport(1, "execution", 1, 1, 0, 1.0, ())

        @staticmethod
        def export(report, path: Path) -> None:
            del report
            path.write_text("{}", encoding="utf-8")

    def fake_agent_solver(provider, **kwargs):
        del provider
        seen.update(kwargs)
        return lambda task, workspace: None

    monkeypatch.setattr(run_execution_eval, "load_execution_tasks", lambda suite: (task,))
    monkeypatch.setattr(run_execution_eval, "ExecutionRunner", FakeRunner)
    monkeypatch.setattr(run_execution_eval, "agent_solver", fake_agent_solver)
    monkeypatch.setattr(
        run_execution_eval, "create_provider_from_env", lambda *args, **kwargs: object()
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_execution_eval.py",
            "--trace",
            str(trace),
            "--output",
            str(output),
        ],
    )
    assert run_execution_eval.main() == 0
    assert seen["sink"].path == trace
    assert output.read_text(encoding="utf-8") == "{}"
    capsys.readouterr()


def test_run_execution_eval_compares_baseline_and_gates_regressions(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    import sys

    from agi_coding_agent.execution import (
        ExecutionCase,
        ExecutionReport,
        ExecutionRunner,
        ExecutionTask,
    )
    from scripts import run_execution_eval

    task = ExecutionTask("t", "prompt", tmp_path, (("python", "-c", "pass"),))
    baseline_report = ExecutionReport(
        1,
        "execution",
        1,
        1,
        0,
        1.0,
        (ExecutionCase("t", True, ()),),
    )
    baseline_path = tmp_path / "baseline.json"
    ExecutionRunner.export(baseline_report, baseline_path)
    current_report = ExecutionReport(
        1,
        "execution",
        1,
        0,
        1,
        0.0,
        (ExecutionCase("t", False, (), "AgentRunError"),),
    )
    comparison_path = tmp_path / "comparison.json"
    output = tmp_path / "report.json"

    class FakeRunner:
        def __init__(self, sandbox_factory) -> None:
            del sandbox_factory

        def run(self, tasks, solver):
            del tasks, solver
            return current_report

        @staticmethod
        def export(report, path: Path) -> None:
            ExecutionRunner.export(report, path)

    monkeypatch.setattr(run_execution_eval, "load_execution_tasks", lambda suite: (task,))
    monkeypatch.setattr(run_execution_eval, "ExecutionRunner", FakeRunner)
    monkeypatch.setattr(
        run_execution_eval, "agent_solver", lambda provider, **kwargs: (lambda t, w: None)
    )
    monkeypatch.setattr(
        run_execution_eval, "create_provider_from_env", lambda *args, **kwargs: object()
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_execution_eval.py",
            "--output",
            str(output),
            "--baseline-report",
            str(baseline_path),
            "--comparison-output",
            str(comparison_path),
            "--fail-on-regression",
        ],
    )
    assert run_execution_eval.main() == 1
    payload = json.loads(comparison_path.read_text(encoding="utf-8"))
    assert payload["regressed"] == 1
    assert payload["resolve_rate_delta"] == -1.0
    capsys.readouterr()
