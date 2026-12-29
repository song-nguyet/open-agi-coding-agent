import json
from pathlib import Path

import pytest

from agi_coding_agent.memory import MemoryStore
from agi_coding_agent.memory_approval import (
    MemoryApproval,
    approve_memory_candidate,
    load_memory_candidates,
    memory_candidate_fingerprint,
)
from agi_coding_agent.memory_mining import export_memory_candidates, mine_memory_candidates
from agi_coding_agent.trajectory import create_record


def _candidates():
    records = (
        create_record(task_id="t1", provider="p", model="m", status="failed", failure_code="AssertionError"),
        create_record(task_id="t2", provider="p", model="m", status="failed", failure_code="AssertionError"),
    )
    return mine_memory_candidates(records, min_support=2)


def test_approve_memory_candidate_requires_matching_fingerprint(tmp_path: Path) -> None:
    candidate = _candidates()[0]
    fingerprint = memory_candidate_fingerprint(candidate)
    store = MemoryStore(tmp_path / "memory.jsonl")
    with pytest.raises(PermissionError):
        approve_memory_candidate(candidate, MemoryApproval("wrong", "operator"), store)
    with pytest.raises(PermissionError):
        approve_memory_candidate(candidate, MemoryApproval(fingerprint, "   "), store)
    assert store.approved() == ()

    record = approve_memory_candidate(candidate, MemoryApproval(fingerprint, "operator"), store)
    assert record.approved is True
    assert record.record_id == candidate.candidate_id
    assert record.content == candidate.content
    assert record.source == candidate.source
    assert record.confidence == candidate.confidence
    approved = store.approved()
    assert len(approved) == 1
    assert approved[0].content == candidate.content
    with pytest.raises(ValueError):
        approve_memory_candidate(candidate, MemoryApproval(fingerprint, "operator"), store)


def test_fingerprint_changes_when_candidate_changes() -> None:
    from dataclasses import replace

    candidate = _candidates()[0]
    original = memory_candidate_fingerprint(candidate)
    assert original == memory_candidate_fingerprint(candidate)
    changed = replace(candidate, confidence=0.99)
    assert memory_candidate_fingerprint(changed) != original


def test_export_and_load_memory_candidates_roundtrip(tmp_path: Path) -> None:
    candidates = _candidates()
    path = tmp_path / "memory-candidates.json"
    export_memory_candidates(candidates, path)
    loaded = load_memory_candidates(path)
    assert loaded == candidates
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["schema_version"] = 2
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError):
        load_memory_candidates(path)
