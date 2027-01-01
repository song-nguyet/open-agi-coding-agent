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


def test_approve_memory_candidate_cli_lists_without_memory_file(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    import sys

    from scripts import approve_memory_candidate

    candidate = _candidates()[0]
    path = tmp_path / "memory-candidates.json"
    export_memory_candidates((candidate,), path)
    monkeypatch.setattr(
        sys,
        "argv",
        ["approve_memory_candidate.py", "--candidates", str(path), "--list"],
    )
    assert approve_memory_candidate.main() == 0
    output = capsys.readouterr().out
    assert candidate.candidate_id in output
    assert memory_candidate_fingerprint(candidate) in output


def test_approve_memory_candidate_supports_validated_expiry(tmp_path: Path) -> None:
    candidate = _candidates()[0]
    fingerprint = memory_candidate_fingerprint(candidate)
    store = MemoryStore(tmp_path / "memory.jsonl")
    with pytest.raises(ValueError):
        approve_memory_candidate(
            candidate,
            MemoryApproval(fingerprint, "operator"),
            store,
            expires_at="not-a-date",
        )
    assert store.approved() == ()
    record = approve_memory_candidate(
        candidate,
        MemoryApproval(fingerprint, "operator"),
        MemoryStore(tmp_path / "expired.jsonl"),
        expires_at="2000-01-01T00:00:00+00:00",
    )
    assert record.expires_at == "2000-01-01T00:00:00+00:00"


def test_approve_memory_candidate_cli_accepts_expires_at(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    import sys

    from scripts import approve_memory_candidate

    candidate = _candidates()[0]
    path = tmp_path / "memory-candidates.json"
    export_memory_candidates((candidate,), path)
    memory_file = tmp_path / "memory.jsonl"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "approve_memory_candidate.py",
            "--candidates",
            str(path),
            "--memory-file",
            str(memory_file),
            "--candidate-id",
            candidate.candidate_id,
            "--operator",
            "operator",
            "--fingerprint",
            memory_candidate_fingerprint(candidate),
            "--expires-at",
            "2030-01-01T00:00:00+00:00",
        ],
    )
    assert approve_memory_candidate.main() == 0
    records = MemoryStore(memory_file).approved()
    assert len(records) == 1
    assert records[0].expires_at == "2030-01-01T00:00:00+00:00"
    capsys.readouterr()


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


def test_load_memory_candidates_rejects_symlink_and_oversized_file(
    tmp_path: Path, monkeypatch
) -> None:
    from agi_coding_agent import memory_approval
    from agi_coding_agent.memory_approval import MemoryApprovalError

    path = tmp_path / "candidates.json"
    path.write_text(
        json.dumps({"schema_version": 1, "total": 0, "candidates": []}),
        encoding="utf-8",
    )
    link = tmp_path / "link.json"
    link.symlink_to(path)
    with pytest.raises(MemoryApprovalError):
        load_memory_candidates(link)
    monkeypatch.setattr(memory_approval, "MAX_CANDIDATE_BYTES", 10)
    with pytest.raises(MemoryApprovalError):
        load_memory_candidates(path)
