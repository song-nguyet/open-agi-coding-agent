import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

from agi_coding_agent.agent import Agent
from agi_coding_agent.benchmark import BenchmarkCase, BenchmarkReport, BenchmarkRunner
from agi_coding_agent.evaluation import EvaluationTask, load_tasks
from agi_coding_agent.models import AgentResult


def test_benchmark_report_is_planning_smoke_and_counts_failure(tmp_path: Path) -> None:
    tasks = (
        EvaluationTask("b", "Review code", ("not-evaluated",)),
        EvaluationTask("a", "Fix a test", ("bounded",)),
    )
    counter = iter((100, 110, 140, 160))
    runner = BenchmarkRunner(clock_ns=lambda: next(counter))
    report = runner.run(tasks, tmp_path)
    assert report.evaluation_mode == "planning_smoke"
    assert [case.task_id for case in report.cases] == ["a", "b"]
    assert report.total == 2
    assert report.passed == 2
    assert report.pass_rate == report.pass_at_1 == 1.0
    assert report.cases[0].latency_ns == 10
    assert report.cases[0].plan_status == "planned"
    assert report.cases[0].failure_code is None


def test_benchmark_does_not_count_completed_as_planning_pass(tmp_path: Path) -> None:
    def planner(task):
        return AgentResult(task.task_id, "completed", "not a planning smoke pass")
    report = BenchmarkRunner(plan=planner, clock_ns=iter((1, 4)).__next__).run(
        (EvaluationTask("a", "prompt", ("ignored",)),), tmp_path
    )
    assert report.passed == 0
    assert report.failed == 1
    assert report.pass_rate == report.pass_at_1 == 0.0


def test_benchmark_records_failure_code_and_keeps_running(tmp_path: Path) -> None:
    def planner(task):
        if task.task_id == "bad":
            raise RuntimeError("sensitive exception detail")
        return Agent().plan(task)
    report = BenchmarkRunner(plan=planner).run(
        (EvaluationTask("bad", "prompt", ("x",)), EvaluationTask("ok", "prompt", ("x",))),
        tmp_path,
    )
    assert report.failed == 1
    assert report.failure_counts == {"RuntimeError": 1}
    assert report.cases[0].failure_code == "RuntimeError"
    assert "sensitive" not in json.dumps(report.to_dict())


def test_benchmark_rejects_empty_and_duplicate_suite(tmp_path: Path) -> None:
    runner = BenchmarkRunner()
    with pytest.raises(ValueError):
        runner.run((), tmp_path)
    duplicate = EvaluationTask("same", "prompt", ("x",))
    with pytest.raises(ValueError):
        runner.run((duplicate, duplicate), tmp_path)


def test_benchmark_export_can_omit_timing_for_stable_bytes(tmp_path: Path) -> None:
    task = EvaluationTask("a", "prompt", ("x",))
    report_a = BenchmarkRunner(clock_ns=iter((10, 20)).__next__).run((task,), tmp_path)
    report_b = BenchmarkRunner(clock_ns=iter((30, 80)).__next__).run((task,), tmp_path)
    path_a = tmp_path / "a.json"
    path_b = tmp_path / "b.json"
    BenchmarkRunner.export(report_a, path_a, include_timing=False)
    BenchmarkRunner.export(report_b, path_b, include_timing=False)
    assert path_a.read_bytes() == path_b.read_bytes()
    assert "latency_ns" not in path_a.read_text(encoding="utf-8")


REPO_ROOT = Path(__file__).resolve().parents[1]
COMMITTED_SUITE = REPO_ROOT / "evals" / "benchmark50"
GENERATOR_PATH = REPO_ROOT / "scripts" / "generate_benchmark_tasks.py"
BENCHMARK_SCRIPT = REPO_ROOT / "scripts" / "run_benchmark.py"


def _load_generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("generate_benchmark_tasks", GENERATOR_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _load_benchmark_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_benchmark_script", BENCHMARK_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_generator_is_byte_deterministic(tmp_path: Path) -> None:
    generate = _load_generator().generate
    left = tmp_path / "left"
    right = tmp_path / "right"
    generate(left)
    generate(right)
    left_files = sorted(left.glob("*.json"))
    right_files = sorted(right.glob("*.json"))
    assert len(left_files) == len(right_files) == 50
    assert [path.read_bytes() for path in left_files] == [path.read_bytes() for path in right_files]
    committed = sorted(COMMITTED_SUITE.glob("*.json"))
    assert [path.name for path in left_files] == [path.name for path in committed]
    assert [path.read_bytes() for path in left_files] == [path.read_bytes() for path in committed]


def test_generator_removes_stale_benchmark_files(tmp_path: Path) -> None:
    generate = _load_generator().generate
    stale = tmp_path / "bench-999.json"
    stale.write_text("{}", encoding="utf-8")
    generate(tmp_path)
    assert not stale.exists()
    assert len(list(tmp_path.glob("bench-*.json"))) == 50


def test_generated_suite_has_exactly_fifty_unique_tasks() -> None:
    tasks = load_tasks(COMMITTED_SUITE)
    assert len(tasks) == 50
    assert len({task.task_id for task in tasks}) == 50
    assert {task.category for task in tasks} == {
        "bug-fix", "test-generation", "refactor", "documentation", "dependency-migration", "diagnosis"
    }


def test_run_benchmark_gate_exits_nonzero_on_case_failure(tmp_path: Path, monkeypatch, capsys) -> None:
    script = _load_benchmark_script()
    case = BenchmarkCase("a", None, False, 0, "RuntimeError")
    report = BenchmarkReport(
        1, "planning_smoke", 1, 0, 1, 0.0, 0.0, 0, {"failed": 1}, {"RuntimeError": 1}, (case,)
    )

    class FailingRunner:
        def run(self, tasks, workspace):
            return report

        @staticmethod
        def export(report, path, include_timing=True):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}", encoding="utf-8")

    monkeypatch.setattr(script, "BenchmarkRunner", FailingRunner)
    monkeypatch.setattr(script, "load_tasks", lambda suite: (EvaluationTask("a", "x", ("ok",)),))
    output = tmp_path / "report.json"

    monkeypatch.setattr(
        sys,
        "argv",
        ["run_benchmark.py", "--suite", str(tmp_path), "--output", str(output), "--fail-on-failure"],
    )
    assert script.main() == 1
    assert output.exists()
    capsys.readouterr()

    monkeypatch.setattr(sys, "argv", ["run_benchmark.py", "--suite", str(tmp_path), "--output", str(output)])
    assert script.main() == 0
