"""Operator-approved promotion of mined memory candidates into MemoryStore."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .memory import MemoryRecord, MemoryStore
from .memory_mining import MemoryCandidate
from .models import utc_now

MAX_CANDIDATE_BYTES = 5_000_000


class MemoryApprovalError(ValueError):
    """Raised when a memory candidate file is invalid."""


@dataclass(frozen=True)
class MemoryApproval:
    fingerprint: str
    operator: str


def memory_candidate_fingerprint(candidate: MemoryCandidate) -> str:
    payload = candidate.to_dict()
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def load_memory_candidates(path: Path) -> tuple[MemoryCandidate, ...]:
    if path.is_symlink() or not path.is_file():
        raise MemoryApprovalError("memory candidate file must be a regular file")
    try:
        if path.stat().st_size > MAX_CANDIDATE_BYTES:
            raise MemoryApprovalError("memory candidate file exceeds size limit")
        payload = json.loads(path.read_text(encoding="utf-8"))
    except MemoryApprovalError:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MemoryApprovalError("memory candidate file is invalid") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise MemoryApprovalError("unsupported memory candidate schema")
    raw = payload.get("candidates")
    if not isinstance(raw, list) or payload.get("total") != len(raw):
        raise MemoryApprovalError("memory candidate list is invalid")
    candidates: list[MemoryCandidate] = []
    for item in raw:
        if not isinstance(item, dict):
            raise MemoryApprovalError("memory candidate is invalid")
        candidate_id = item.get("candidate_id")
        content = item.get("content")
        source = item.get("source")
        confidence = item.get("confidence")
        support = item.get("support")
        raw_tasks = item.get("task_ids")
        approved = item.get("approved")
        if (
            not isinstance(candidate_id, str)
            or not candidate_id
            or not isinstance(content, str)
            or not content
            or not isinstance(source, str)
            or not source
            or not isinstance(confidence, (int, float))
            or isinstance(confidence, bool)
            or not 0.0 <= float(confidence) <= 1.0
            or not isinstance(support, int)
            or isinstance(support, bool)
            or support < 1
            or not isinstance(raw_tasks, list)
            or not all(isinstance(task_id, str) and task_id for task_id in raw_tasks)
            or approved is not False
        ):
            raise MemoryApprovalError("memory candidate is invalid")
        candidates.append(
            MemoryCandidate(
                candidate_id=candidate_id,
                content=content,
                source=source,
                confidence=float(confidence),
                support=support,
                task_ids=tuple(raw_tasks),
                approved=False,
            )
        )
    return tuple(candidates)


def approve_memory_candidate(
    candidate: MemoryCandidate,
    approval: MemoryApproval,
    store: MemoryStore,
    *,
    expires_at: str | None = None,
) -> MemoryRecord:
    """Promote one candidate only with an exact operator approval fingerprint."""
    if not approval.operator.strip() or approval.fingerprint != memory_candidate_fingerprint(candidate):
        raise PermissionError("approval does not match this exact memory candidate")
    if expires_at is not None:
        if not isinstance(expires_at, str) or not expires_at.strip():
            raise MemoryApprovalError("expires_at must be an ISO-8601 timestamp")
        try:
            datetime.fromisoformat(expires_at)
        except ValueError as exc:
            raise MemoryApprovalError("expires_at must be an ISO-8601 timestamp") from exc
    record = MemoryRecord(
        record_id=candidate.candidate_id,
        content=candidate.content,
        source=candidate.source,
        confidence=candidate.confidence,
        created_at=utc_now(),
        expires_at=expires_at,
        approved=True,
    )
    store.add(record)
    return record
