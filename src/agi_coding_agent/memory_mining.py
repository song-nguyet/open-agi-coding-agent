"""Deterministic, approval-gated memory candidates derived from failure trajectories."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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
