import json
import subprocess
from pathlib import Path

import pytest

from agi_coding_agent.execution import ExecutionRunner, ExecutionTask
from agi_coding_agent.sandbox import SandboxResult
from agi_coding_agent.self_improve import (
    ABResult,
    ABRunner,
    PromotionApproval,
    PromotionCandidate,
    mcnemar_exact_p,
    promote_skill,
    promotion_fingerprint,
)
from agi_coding_agent.skills import SkillManifest
from agi_coding_agent.trajectory import TrajectoryStore, create_record, mine_failures


class LocalSandbox:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace

    def run(self, argv: list[str]) -> SandboxResult:
        completed = subprocess.run(
            argv, cwd=self.workspace, capture_output=True, text=True, check=False
        )
        return SandboxResult(completed.returncode, completed.stdout + completed.stderr, False)


def _task(tmp_path: Path) -> tuple[ExecutionTask, ...]:
    task_dir = tmp_path / "task"
    fixture = task_dir / "fixture"
    fixture.mkdir(parents=True)
    (fixture / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    return (
        ExecutionTask(
            "fix-add",
            "Fix add",
            fixture,
            (("python", "-c", "from calc import add; assert add(2, 3) == 5"),),
        ),
    )


def _fix_solver(task, workspace: Path) -> None:
    del task
    (workspace / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")


def _noop_solver(task, workspace: Path) -> None:
    del task, workspace


def test_ab_runner_accepts_improving_candidate(tmp_path: Path) -> None:
    tasks = _task(tmp_path)
    runner = ABRunner(ExecutionRunner(LocalSandbox))
    result = runner.run(
        tasks,
        baseline_solver=_noop_solver,
        candidate_solver=_fix_solver,
        experiment_id="exp-1",
        baseline_id="baseline",
        candidate_id="candidate",
        min_delta=0.5,
    )
    assert isinstance(result, ABResult)
    assert result.total == 1
    assert result.baseline_resolved == 0
    assert result.candidate_resolved == 1
    assert result.delta == 1.0
    assert result.accepted is True
    assert result.reason == "improved"


def test_ab_runner_rejects_non_improving_candidate_and_validates_delta(tmp_path: Path) -> None:
    tasks = _task(tmp_path)
    runner = ABRunner(ExecutionRunner(LocalSandbox))
    result = runner.run(
        tasks,
        baseline_solver=_fix_solver,
        candidate_solver=_fix_solver,
        experiment_id="exp-2",
        baseline_id="baseline",
        candidate_id="candidate",
        min_delta=0.1,
    )
    assert result.delta == 0.0
    assert result.accepted is False
    assert result.reason == "insufficient_delta"
    with pytest.raises(ValueError):
        runner.run(
            tasks,
            baseline_solver=_fix_solver,
            candidate_solver=_fix_solver,
            experiment_id="exp-3",
            baseline_id="b",
            candidate_id="c",
            min_delta=-0.1,
        )


def test_ab_result_export_is_deterministic(tmp_path: Path) -> None:
    tasks = _task(tmp_path)
    runner = ABRunner(ExecutionRunner(LocalSandbox))
    result = runner.run(
        tasks,
        baseline_solver=_noop_solver,
        candidate_solver=_fix_solver,
        experiment_id="exp",
        baseline_id="b",
        candidate_id="c",
        min_delta=0.5,
    )
    path_a = tmp_path / "a.json"
    path_b = tmp_path / "b.json"
    ABRunner.export(result, path_a)
    ABRunner.export(result, path_b)
    assert path_a.read_bytes() == path_b.read_bytes()
    payload = json.loads(path_a.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["accepted"] is True


def _accepted_candidate(tmp_path: Path) -> PromotionCandidate:
    task_dir = tmp_path / "task"
    fixture = task_dir / "fixture"
    fixture.mkdir(parents=True)
    (fixture / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    tasks = (ExecutionTask("fix-add", "Fix add", fixture, (("python", "-c", "from calc import add; assert add(2, 3) == 5"),)),)
    runner = ABRunner(ExecutionRunner(LocalSandbox))
    result = runner.run(
        tasks,
        baseline_solver=_noop_solver,
        candidate_solver=_fix_solver,
        experiment_id="exp",
        baseline_id="b",
        candidate_id="c",
        min_delta=0.5,
    )
    store = TrajectoryStore(tmp_path / "trj.jsonl")
    store.add(create_record(task_id="fix-add", provider="p", model="m", status="failed", failure_code="AssertionError"))
    store.add(create_record(task_id="fix-add-2", provider="p", model="m", status="failed", failure_code="AssertionError"))
    mining = mine_failures(store.records(), min_support=2)
    return PromotionCandidate(mining.candidates[0], result)


def test_promotion_requires_approved_experiment_and_fingerprint(tmp_path: Path) -> None:
    candidate = _accepted_candidate(tmp_path)
    assert candidate.experiment.accepted is True
    fingerprint = promotion_fingerprint(candidate)
    approval = PromotionApproval(fingerprint, "operator")
    out = tmp_path / "skills" / "skill.json"
    manifest = promote_skill(candidate, approval, out)
    loaded = SkillManifest.load(out)
    assert loaded == manifest
    assert manifest.skill_id == candidate.skill.candidate_id
    assert manifest.permissions == ("workspace-read",)
    with pytest.raises(PermissionError):
        promote_skill(candidate, PromotionApproval("wrong", "operator"), tmp_path / "x.json")
    with pytest.raises(PermissionError):
        promote_skill(candidate, PromotionApproval(fingerprint, " "), tmp_path / "y.json")
    with pytest.raises(ValueError):
        promote_skill(candidate, approval, out)


def test_promotion_rejects_unaccepted_experiment(tmp_path: Path) -> None:
    candidate = _accepted_candidate(tmp_path)
    from dataclasses import replace

    rejected = PromotionCandidate(candidate.skill, replace(candidate.experiment, accepted=False))
    with pytest.raises(PermissionError):
        promote_skill(
            rejected,
            PromotionApproval(promotion_fingerprint(rejected), "operator"),
            tmp_path / "rejected.json",
        )


def test_mcnemar_exact_p_values() -> None:
    assert mcnemar_exact_p(0, 0) == 1.0
    assert mcnemar_exact_p(1, 0) == 1.0
    assert mcnemar_exact_p(6, 0) == pytest.approx(0.03125)
    assert mcnemar_exact_p(0, 6) == pytest.approx(0.03125)
    assert mcnemar_exact_p(4, 4) == 1.0
    assert mcnemar_exact_p(5, 1) == pytest.approx(0.21875)
    with pytest.raises(ValueError):
        mcnemar_exact_p(-1, 0)


def test_ab_runner_reports_paired_statistics_and_significance_gate(tmp_path: Path) -> None:
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    (fixture / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    tasks = tuple(
        ExecutionTask(
            f"task-{index}",
            "Fix add",
            fixture,
            (("python", "-c", "from calc import add; assert add(2, 3) == 5"),),
        )
        for index in range(6)
    )
    runner = ABRunner(ExecutionRunner(LocalSandbox))
    result = runner.run(
        tasks,
        baseline_solver=_noop_solver,
        candidate_solver=_fix_solver,
        experiment_id="exp-sig",
        baseline_id="b",
        candidate_id="c",
        min_delta=0.5,
        require_significance=True,
    )
    assert result.wins == 6
    assert result.losses == 0
    assert result.ties == 0
    assert result.p_value == pytest.approx(0.03125)
    assert result.significant is True
    assert result.accepted is True
    assert result.require_significance is True
    one_task = _task(tmp_path / "single")
    single = runner.run(
        one_task,
        baseline_solver=_noop_solver,
        candidate_solver=_fix_solver,
        experiment_id="exp-single",
        baseline_id="b",
        candidate_id="c",
        min_delta=0.5,
        require_significance=True,
    )
    assert single.wins == 1
    assert single.p_value == 1.0
    assert single.significant is False
    assert single.accepted is False
    assert single.reason == "not_significant"
    payload = result.to_dict()
    assert payload["wins"] == 6
    assert payload["significant"] is True
