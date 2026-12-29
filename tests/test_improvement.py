import json
import subprocess
from pathlib import Path

from agi_coding_agent.execution import ExecutionRunner, ExecutionTask
from agi_coding_agent.improvement import ImprovementCycle, ImprovementCycleResult
from agi_coding_agent.sandbox import SandboxResult
from agi_coding_agent.self_improve import ABRunner, PromotionApproval, promotion_fingerprint
from agi_coding_agent.skills import SkillManifest
from agi_coding_agent.trajectory import TrajectoryStore, create_record


class LocalSandbox:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace

    def run(self, argv: list[str]) -> SandboxResult:
        completed = subprocess.run(
            argv, cwd=self.workspace, capture_output=True, text=True, check=False
        )
        return SandboxResult(completed.returncode, completed.stdout + completed.stderr, False)


def _tasks(tmp_path: Path) -> tuple[ExecutionTask, ...]:
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    (fixture / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    return (
        ExecutionTask(
            "fix-add",
            "Fix add",
            fixture,
            (("python", "-c", "from calc import add; assert add(2, 3) == 5"),),
        ),
    )


def _fix(task, workspace: Path) -> None:
    del task
    (workspace / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")


def _noop(task, workspace: Path) -> None:
    del task, workspace


def _store(tmp_path: Path, count: int = 2) -> TrajectoryStore:
    store = TrajectoryStore(tmp_path / "trj.jsonl")
    for index in range(count):
        store.add(
            create_record(
                task_id=f"t{index}",
                provider="p",
                model="m",
                status="failed",
                failure_code="AssertionError",
            )
        )
    return store


def _cycle(tmp_path: Path, store: TrajectoryStore, tasks: tuple[ExecutionTask, ...]) -> ImprovementCycle:
    return ImprovementCycle(store, tasks, min_support=2, runner=ABRunner(ExecutionRunner(LocalSandbox)))


def _run(cycle: ImprovementCycle, *, approval=None, skills_dir=None):
    return cycle.run(
        baseline_solver=_noop,
        candidate_solver=_fix,
        baseline_id="baseline",
        candidate_id="candidate",
        experiment_id="exp-1",
        min_delta=0.5,
        approval=approval,
        skills_dir=skills_dir,
    )


def test_cycle_no_candidate_returns_without_running(tmp_path: Path) -> None:
    store = _store(tmp_path, count=1)
    tasks = _tasks(tmp_path)
    called = []

    def fail_if_called(task, workspace):
        called.append(True)

    cycle = ImprovementCycle(store, tasks, min_support=2, runner=ABRunner(ExecutionRunner(LocalSandbox)))
    result = cycle.run(
        baseline_solver=fail_if_called,
        candidate_solver=fail_if_called,
        baseline_id="b",
        candidate_id="c",
        experiment_id="e",
    )
    assert isinstance(result, ImprovementCycleResult)
    assert result.status == "no_candidate"
    assert result.experiment is None
    assert result.candidate is None
    assert called == []


def test_cycle_rejects_unaccepted_experiment(tmp_path: Path) -> None:
    store = _store(tmp_path)
    tasks = _tasks(tmp_path)
    cycle = _cycle(tmp_path, store, tasks)
    result = cycle.run(
        baseline_solver=_fix,
        candidate_solver=_noop,
        baseline_id="baseline",
        candidate_id="candidate",
        experiment_id="exp-reject",
        min_delta=0.5,
    )
    assert result.status == "rejected"
    assert result.reason == "insufficient_delta"
    assert result.experiment is not None and result.experiment.accepted is False
    assert result.candidate is not None
    assert result.promoted_path is None


def test_cycle_awaits_matching_approval_before_promoting(tmp_path: Path) -> None:
    store = _store(tmp_path)
    tasks = _tasks(tmp_path)
    cycle = _cycle(tmp_path, store, tasks)
    pending = _run(cycle, skills_dir=tmp_path / "skills")
    assert pending.status == "awaiting_approval"
    assert pending.reason == "approval_required"
    assert pending.fingerprint == promotion_fingerprint(pending.candidate)
    assert pending.promoted_path is None
    assert not (tmp_path / "skills").exists()

    mismatch = _run(cycle, approval=PromotionApproval("wrong", "operator"), skills_dir=tmp_path / "skills")
    assert mismatch.status == "awaiting_approval"
    assert mismatch.reason == "approval_mismatch"
    assert not (tmp_path / "skills").exists()


def test_cycle_promotes_after_approval_and_exports_deterministically(tmp_path: Path) -> None:
    store = _store(tmp_path)
    tasks = _tasks(tmp_path)
    cycle = _cycle(tmp_path, store, tasks)
    pending = _run(cycle)
    approval = PromotionApproval(pending.fingerprint, "operator")
    skills_dir = tmp_path / "skills"
    promoted = _run(cycle, approval=approval, skills_dir=skills_dir)
    assert promoted.status == "promoted"
    assert promoted.reason == "promoted"
    assert promoted.promoted_path is not None
    manifest = SkillManifest.load(Path(promoted.promoted_path))
    assert manifest.skill_id == promoted.candidate.skill.candidate_id
    assert manifest.evaluation_refs == promoted.candidate.skill.evaluation_refs

    path_a = tmp_path / "a.json"
    path_b = tmp_path / "b.json"
    promoted.write(path_a)
    promoted.write(path_b)
    assert path_a.read_bytes() == path_b.read_bytes()
    payload = json.loads(path_a.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["status"] == "promoted"
    assert payload["experiment"]["wins"] == 1
    assert payload["fingerprint"] == pending.fingerprint


def test_cycle_requires_skills_dir_on_approved_candidate(tmp_path: Path) -> None:
    store = _store(tmp_path)
    tasks = _tasks(tmp_path)
    cycle = _cycle(tmp_path, store, tasks)
    pending = _run(cycle)
    result = _run(cycle, approval=PromotionApproval(pending.fingerprint, "operator"))
    assert result.status == "awaiting_approval"
    assert result.reason == "skills_dir_required"
    assert result.promoted_path is None
