import json
from pathlib import Path

import pytest

from agi_coding_agent.agent import Agent
from agi_coding_agent.benchmark import BenchmarkRunner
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


def test_generator_is_byte_deterministic(tmp_path: Path) -> None:
    from scripts.generate_benchmark_tasks import generate
    left = tmp_path / "left"
    right = tmp_path / "right"
    generate(left)
    generate(right)
    left_files = sorted(left.glob("*.json"))
    right_files = sorted(right.glob("*.json"))
    assert len(left_files) == len(right_files) == 50
    assert [path.read_bytes() for path in left_files] == [path.read_bytes() for path in right_files]


def test_generated_suite_has_exactly_fifty_unique_tasks() -> None:
    tasks = load_tasks(Path("evals/benchmark50"))
    assert len(tasks) == 50
    assert len({task.task_id for task in tasks}) == 50
    assert {task.category for task in tasks} == {
        "bug-fix", "test-generation", "refactor", "documentation", "dependency-migration", "diagnosis"
    }
