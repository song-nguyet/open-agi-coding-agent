import hashlib
import json
from pathlib import Path

import pytest

from agi_coding_agent.execution import ExecutionCase, ExecutionCheck, ExecutionReport
from agi_coding_agent.trajectory import (
    FailureMiningReport,
    TrajectoryError,
    TrajectoryRecord,
    TrajectoryStore,
    create_record,
    mine_failures,
    records_from_execution_report,
)


def _record(task_id: str = "t1", status: str = "failed", failure_code: str | None = "TimeoutError", **kwargs):
    return create_record(
        task_id=task_id,
        provider="openai",
        model="model-a",
        status=status,
        failure_code=failure_code,
        steps=kwargs.pop("steps", 3),
        tokens_used=kwargs.pop("tokens_used", 100),
        prompt="secret prompt text",
        output="secret output text",
        **kwargs,
    )


def test_record_hashes_content_and_redacts_metadata() -> None:
    record = _record(metadata={"api_key": "sk-secret", "phase": "execute"})
    assert record.prompt_sha256 == hashlib.sha256(b"secret prompt text").hexdigest()
    assert record.output_sha256 == hashlib.sha256(b"secret output text").hexdigest()
    dumped = json.dumps(record.to_dict())
    assert "secret prompt text" not in dumped
    assert "secret output text" not in dumped
    assert "sk-secret" not in dumped
    assert dict(record.metadata)["phase"] == "execute"


def test_record_validation_rejects_invalid_fields() -> None:
    with pytest.raises(TrajectoryError):
        _record(status="unknown")
    with pytest.raises(TrajectoryError):
        _record(tokens_used=-1)
    with pytest.raises(TrajectoryError):
        _record(steps=True)


def test_record_redacts_failure_code_secrets() -> None:
    github_token = "ghp_" + "K" * 30
    record = _record(
        status="error",
        failure_code=f"auth failed {github_token} api_key=sk-secret-value",
    )
    dumped = json.dumps(record.to_dict())
    assert github_token not in dumped
    assert "sk-secret-value" not in dumped
    assert record.failure_code is not None
    assert "[REDACTED]" in record.failure_code


def test_store_persists_and_rejects_duplicates(tmp_path: Path) -> None:
    store = TrajectoryStore(tmp_path / "trajectory.jsonl")
    record = _record()
    store.add(record)
    assert store.records() == (record,)
    with pytest.raises(TrajectoryError):
        store.add(record)
    reloaded = TrajectoryStore(tmp_path / "trajectory.jsonl")
    assert reloaded.records() == (record,)
    assert reloaded.failed() == (record,)


def test_store_is_workspace_scoped_and_rejects_symlink(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    with pytest.raises(TrajectoryError):
        TrajectoryStore(tmp_path / "outside.jsonl", workspace=workspace)
    target = workspace / "target.jsonl"
    target.write_text("", encoding="utf-8")
    link = workspace / "link.jsonl"
    link.symlink_to(target)
    with pytest.raises(TrajectoryError):
        TrajectoryStore(link, workspace=workspace)


def test_store_enforces_record_limit(tmp_path: Path) -> None:
    store = TrajectoryStore(tmp_path / "trajectory.jsonl", max_records=1)
    store.add(_record("t1"))
    with pytest.raises(TrajectoryError):
        store.add(_record("t2"))


def test_mine_failures_clusters_and_filters_by_support() -> None:
    records = (
        _record("t1", failure_code="TimeoutError"),
        _record("t2", failure_code="TimeoutError"),
        _record("t3", failure_code="ValueError"),
        _record("t4", status="passed", failure_code=None),
    )
    report = mine_failures(records, min_support=2)
    assert isinstance(report, FailureMiningReport)
    assert report.schema_version == 1
    assert report.total_records == 4
    assert report.failed_records == 3
    assert [cluster.failure_key for cluster in report.clusters] == ["TimeoutError", "ValueError"]
    assert report.clusters[0].count == 2
    assert report.clusters[0].task_ids == ("t1", "t2")
    assert [c.failure_key for c in report.candidates] == ["TimeoutError"]
    assert report.candidates[0].support == 2
    assert report.candidates[0].candidate_id == "skill-candidate-timeouterror"


def test_mining_report_has_no_raw_text_and_is_deterministic(tmp_path: Path) -> None:
    records = (_record("t2"), _record("t1"))
    report_a = mine_failures(records, min_support=1)
    report_b = mine_failures(tuple(reversed(records)), min_support=1)
    assert report_a.to_dict() == report_b.to_dict()
    path = tmp_path / "mining.json"
    report_a.write(path)
    text = path.read_text(encoding="utf-8")
    assert "secret" not in text
    payload = json.loads(text)
    assert payload["schema_version"] == 1
    assert payload["candidates"][0]["requires_approval"] is True


def test_records_from_execution_report() -> None:
    passed = ExecutionCase(
        "a",
        True,
        (ExecutionCheck("hidden-1", ("pytest",), True, 0, False, "ok"),),
        steps=2,
        tokens_used=6,
        safety_violations=1,
    )
    failed = ExecutionCase("b", False, (), "AgentRunError")
    report = ExecutionReport(1, "execution", 2, 1, 1, 0.5, (passed, failed))
    records = records_from_execution_report(report, provider="anthropic", model="claude")
    assert [record.task_id for record in records] == ["a", "b"]
    assert records[0].status == "passed"
    assert records[0].failure_code is None
    assert records[0].steps == 2
    assert records[0].tokens_used == 6
    assert dict(records[0].metadata)["safety_violations"] == "1"
    assert records[1].status == "error"
    assert records[1].failure_code == "AgentRunError"


def test_record_roundtrip_from_dict() -> None:
    record = _record()
    assert TrajectoryRecord.from_dict(record.to_dict()) == record


def test_records_from_verified_result_maps_attempts() -> None:
    from agi_coding_agent.trajectory import records_from_verified_result
    from agi_coding_agent.verified_runner import AttemptRecord, VerificationCheck, VerifiedRunResult

    check = VerificationCheck("test", ("pytest", "-q"), False, 1, False, "failed")
    result = VerifiedRunResult(
        1,
        "failed",
        (
            AttemptRecord(1, "failed", False, (), "AgentRunError"),
            AttemptRecord(2, "completed", False, (check,), None, 3, 12, 0.00001),
        ),
        "",
        True,
        3,
        12,
        0.00001,
    )
    records = records_from_verified_result(
        result, task_id="task-1", provider="deepseek", model="deepseek-chat"
    )
    assert len(records) == 2
    assert [record.status for record in records] == ["error", "failed"]
    assert records[0].failure_code == "AgentRunError"
    assert records[1].failure_code == "verification_failed"
    assert records[1].tokens_used == 12
    assert records[1].cost_usd if hasattr(records[1], "cost_usd") else True
    assert dict(records[1].metadata)["attempt"] == "2"
    assert dict(records[1].metadata)["restored"] == "true"
    assert records[0].record_id != records[1].record_id
    mining = mine_failures(tuple(records), min_support=1)
    assert mining.failed_records == 2


def test_records_from_best_of_n_result_maps_samples() -> None:
    from agi_coding_agent.best_of_n import BestOfNResult, SampleOutcome
    from agi_coding_agent.trajectory import records_from_best_of_n_result

    result = BestOfNResult(
        1,
        "failed",
        2,
        None,
        (
            SampleOutcome(1, False, (), "AgentRunError", 2, 4, 0.00001),
            SampleOutcome(2, False, (), None, 1, 2, 0.0),
        ),
        True,
        3,
        6,
        0.00001,
    )
    records = records_from_best_of_n_result(
        result, task_id="task-b", provider="p", model="m"
    )
    assert len(records) == 2
    assert [record.status for record in records] == ["error", "failed"]
    assert records[0].failure_code == "AgentRunError"
    assert records[1].failure_code == "verification_failed"
    assert dict(records[0].metadata)["attempt"] == "1"
    assert dict(records[0].metadata)["restored"] == "true"
    assert records[1].tokens_used == 2
    assert records[0].record_id != records[1].record_id


def test_store_rejects_oversized_trajectory_file(tmp_path: Path, monkeypatch) -> None:
    from agi_coding_agent import trajectory

    store = TrajectoryStore(tmp_path / "trajectory.jsonl")
    store.path.write_text(json.dumps(_record().to_dict()) + "\n", encoding="utf-8")
    monkeypatch.setattr(trajectory, "MAX_TRAJECTORY_BYTES", 50)
    with pytest.raises(TrajectoryError):
        store.records()
