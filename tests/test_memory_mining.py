import json
from pathlib import Path

import pytest

from agi_coding_agent.memory_mining import (
    MemoryCandidate,
    MemoryMiningError,
    export_memory_candidates,
    mine_memory_candidates,
)
from agi_coding_agent.trajectory import create_record


def _record(task_id: str, status: str, failure_code: str | None) -> object:
    return create_record(
        task_id=task_id,
        provider="p",
        model="m",
        status=status,
        failure_code=failure_code,
        prompt="raw secret prompt",
        output="raw secret output",
    )


def test_memory_mining_filters_by_support_and_hides_raw_text(tmp_path: Path) -> None:
    records = (
        _record("t1", "failed", "AssertionError"),
        _record("t2", "failed", "AssertionError"),
        _record("t3", "failed", "TimeoutError"),
        _record("t4", "passed", None),
    )
    candidates = mine_memory_candidates(records, min_support=2)
    assert len(candidates) == 1
    candidate = candidates[0]
    assert isinstance(candidate, MemoryCandidate)
    assert candidate.support == 2
    assert candidate.task_ids == ("t1", "t2")
    assert candidate.approved is False
    assert candidate.candidate_id == "mem-candidate-assertionerror"
    assert "AssertionError" in candidate.content
    assert candidate.source == "trajectory:AssertionError"
    dumped = json.dumps([item.to_dict() for item in candidates])
    assert "raw secret" not in dumped


def test_memory_mining_is_deterministic_and_validates(min_support: int | None = None) -> None:
    records = (
        _record("t2", "failed", "AssertionError"),
        _record("t1", "failed", "AssertionError"),
    )
    first = mine_memory_candidates(records, min_support=2)
    second = mine_memory_candidates(tuple(reversed(records)), min_support=2)
    assert first == second
    with pytest.raises(MemoryMiningError):
        mine_memory_candidates(records, min_support=0)
    assert mine_memory_candidates(records, min_support=3) == ()


def test_memory_candidates_export_is_deterministic(tmp_path: Path) -> None:
    records = (_record("t1", "failed", "AssertionError"),)
    candidates = mine_memory_candidates(records, min_support=1)
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    export_memory_candidates(candidates, a)
    export_memory_candidates(candidates, b)
    assert a.read_bytes() == b.read_bytes()
    payload = json.loads(a.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["total"] == 1
    assert payload["candidates"][0]["approved"] is False
