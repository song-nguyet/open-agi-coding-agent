"""Deterministic, approval-gated memory candidates derived from failure trajectories."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from .memory import MemoryRecord, MemoryStore, new_memory
from .trajectory import TrajectoryRecord


class MemoryMiningError(ValueError):
    """Raised when memory candidate mining parameters are invalid."""


@dataclass(frozen=True)
class MemoryCandidate:
    candidate_id: str
    content: str
    source: str
    confidence: float
    support: int
    task_ids: tuple[str, ...]
    approved: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "content": self.content,
            "source": self.source,
            "confidence": self.confidence,
            "support": self.support,
            "task_ids": list(self.task_ids),
            "approved": self.approved,
        }


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return cleaned[:44] or "unknown"


def mine_memory_candidates(
    records: tuple[TrajectoryRecord, ...],
    *,
    min_support: int = 2,
    max_task_refs: int = 10,
) -> tuple[MemoryCandidate, ...]:
    if min_support < 1 or max_task_refs < 1:
        raise MemoryMiningError("mining limits must be positive")
    groups: dict[str, list[TrajectoryRecord]] = {}
    for record in records:
        if record.status == "passed":
            continue
        key = record.failure_code or record.status
        groups.setdefault(key, []).append(record)
    candidates: list[MemoryCandidate] = []
    used_ids: set[str] = set()
    for key, items in sorted(groups.items(), key=lambda pair: (-len(pair[1]), pair[0])):
        if len(items) < min_support:
            continue
        base_id = f"mem-candidate-{_slug(key)}"
        candidate_id = base_id
        suffix = 2
        while candidate_id in used_ids:
            candidate_id = f"{base_id}-{suffix}"
            suffix += 1
        used_ids.add(candidate_id)
        task_ids = tuple(sorted({item.task_id for item in items})[:max_task_refs])
        confidence = round(min(0.9, 0.5 + 0.05 * len(items)), 3)
        content = (
            f"Failure cluster {key} occurred {len(items)} times across tasks "
            f"{', '.join(task_ids)}; add a bounded reproduction or verification step "
            "before editing."
        )
        candidates.append(
            MemoryCandidate(
                candidate_id=candidate_id,
                content=content,
                source=f"trajectory:{key}",
                confidence=confidence,
                support=len(items),
                task_ids=task_ids,
            )
        )
    return tuple(candidates)


def export_memory_candidates(candidates: tuple[MemoryCandidate, ...], path: Path) -> None:
    payload = {
        "schema_version": 1,
        "total": len(candidates),
        "candidates": [candidate.to_dict() for candidate in candidates],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


@dataclass(frozen=True)
class MemoryPromotionApproval:
    fingerprint: str
    operator: str


def memory_candidate_fingerprint(candidate: MemoryCandidate) -> str:
    payload = json.dumps(candidate.to_dict(), sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def load_memory_candidates(path: Path) -> tuple[MemoryCandidate, ...]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MemoryMiningError("memory candidate file is invalid") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise MemoryMiningError("memory candidate file has an unsupported schema")
    raw_candidates = payload.get("candidates")
    if not isinstance(raw_candidates, list) or len(raw_candidates) > 1000:
        raise MemoryMiningError("memory candidate list is invalid")
    candidates: list[MemoryCandidate] = []
    for item in raw_candidates:
        if not isinstance(item, dict):
            raise MemoryMiningError("memory candidate entry is invalid")
        candidate_id = item.get("candidate_id")
        content = item.get("content")
        source = item.get("source")
        confidence = item.get("confidence")
        support = item.get("support")
        task_ids = item.get("task_ids")
        approved = item.get("approved")
        if (
            not isinstance(candidate_id, str)
            or not candidate_id
            or not isinstance(content, str)
            or not content
            or not isinstance(source, str)
            or not source
            or isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not 0.0 <= confidence <= 1.0
            or isinstance(support, bool)
            or not isinstance(support, int)
            or support < 1
            or not isinstance(task_ids, list)
            or not all(isinstance(task_id, str) and task_id for task_id in task_ids)
            or approved is not False
        ):
            raise MemoryMiningError("memory candidate entry is invalid")
        candidates.append(
            MemoryCandidate(
                candidate_id=candidate_id,
                content=content,
                source=source,
                confidence=float(confidence),
                support=support,
                task_ids=tuple(task_ids),
                approved=False,
            )
        )
    return tuple(candidates)


def promote_memory_candidate(
    candidate: MemoryCandidate,
    approval: MemoryPromotionApproval,
    store: MemoryStore,
    *,
    expires_at: str | None = None,
) -> MemoryRecord:
    if not approval.operator.strip() or approval.fingerprint != memory_candidate_fingerprint(
        candidate
    ):
        raise PermissionError("approval does not match this exact memory candidate")
    digest = hashlib.sha256(candidate.candidate_id.encode("utf-8")).hexdigest()[:24]
    record = replace(
        new_memory(
            candidate.content,
            candidate.source,
            approved=True,
            confidence=candidate.confidence,
        ),
        record_id=f"mem-cand-{digest}",
        expires_at=expires_at,
    )
    store.add(record)
    return record
