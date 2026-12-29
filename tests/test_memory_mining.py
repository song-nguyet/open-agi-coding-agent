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


def test_memory_candidate_promotion_requires_exact_approval(tmp_path: Path) -> None:
    from dataclasses import replace

    from agi_coding_agent.memory import MemoryStore
    from agi_coding_agent.memory_mining import (
        MemoryPromotionApproval,
        memory_candidate_fingerprint,
        promote_memory_candidate,
    )

    candidate = mine_memory_candidates((_record("t1", "failed", "AssertionError"),), min_support=1)[0]
    fingerprint = memory_candidate_fingerprint(candidate)
    assert memory_candidate_fingerprint(candidate) == fingerprint
    changed = replace(candidate, content=candidate.content + " updated")
    assert memory_candidate_fingerprint(changed) != fingerprint

    store = MemoryStore(tmp_path / "memory.jsonl")
    with pytest.raises(PermissionError):
        promote_memory_candidate(
            candidate, MemoryPromotionApproval("wrong", "reviewer"), store
        )
    with pytest.raises(PermissionError):
        promote_memory_candidate(candidate, MemoryPromotionApproval(fingerprint, " "), store)
    assert store.approved() == ()

    record = promote_memory_candidate(
        candidate,
        MemoryPromotionApproval(fingerprint, "reviewer"),
        store,
        expires_at="2030-01-01T00:00:00+00:00",
    )
    assert record.approved is True
    assert record.content == candidate.content
    assert record.source == candidate.source
    assert record.expires_at == "2030-01-01T00:00:00+00:00"
    assert store.approved() == (record,)
    with pytest.raises(ValueError):
        promote_memory_candidate(
            candidate, MemoryPromotionApproval(fingerprint, "reviewer"), store
        )


def test_approve_memory_candidate_script_lists_and_approves(tmp_path: Path, monkeypatch, capsys) -> None:
    import sys

    from agi_coding_agent.memory import MemoryStore
    from agi_coding_agent.memory_mining import (
        export_memory_candidates,
        memory_candidate_fingerprint,
    )
    from scripts import approve_memory_candidate

    candidate = mine_memory_candidates((_record("t1", "failed", "AssertionError"),), min_support=1)[0]
    candidates_file = tmp_path / "candidates.json"
    export_memory_candidates((candidate,), candidates_file)
    monkeypatch.setattr(
        sys,
        "argv",
        ["approve_memory_candidate.py", "--candidates", str(candidates_file), "--list"],
    )
    assert approve_memory_candidate.main() == 0
    listing = capsys.readouterr().out
    fingerprint = memory_candidate_fingerprint(candidate)
    assert candidate.candidate_id in listing
    assert fingerprint in listing

    memory_file = tmp_path / "memory.jsonl"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "approve_memory_candidate.py",
            "--candidates",
            str(candidates_file),
            "--memory-file",
            str(memory_file),
            "--candidate-id",
            candidate.candidate_id,
            "--operator",
            "reviewer",
            "--fingerprint",
            "wrong",
        ],
    )
    assert approve_memory_candidate.main() == 2
    assert "error:" in capsys.readouterr().err
    assert MemoryStore(memory_file).approved() == ()

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "approve_memory_candidate.py",
            "--candidates",
            str(candidates_file),
            "--memory-file",
            str(memory_file),
            "--candidate-id",
            candidate.candidate_id,
            "--operator",
            "reviewer",
            "--fingerprint",
            fingerprint,
        ],
    )
    assert approve_memory_candidate.main() == 0
    assert len(MemoryStore(memory_file).approved()) == 1
    capsys.readouterr()
