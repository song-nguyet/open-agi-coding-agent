"""Explicitly approved, provenance-aware local memory."""

from __future__ import annotations

import json
import math
import os
import tempfile
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock


@dataclass(frozen=True)
class MemoryRecord:
    record_id: str
    content: str
    source: str
    confidence: float
    created_at: str
    expires_at: str | None = None
    approved: bool = False


class MemoryStore:
    """JSONL store that only returns approved, unexpired memory records."""

    def __init__(
        self,
        path: Path,
        max_record_chars: int = 4000,
        max_records: int = 1000,
        workspace: Path | None = None,
        max_file_bytes: int = 5_000_000,
    ) -> None:
        if max_record_chars < 1 or max_records < 1 or max_file_bytes < 1:
            raise ValueError("memory limits must be positive")
        self.workspace = workspace.expanduser().resolve(strict=True) if workspace is not None else None
        if self.workspace is not None and not self.workspace.is_dir():
            raise ValueError("workspace must be a directory")
        self.path = path.expanduser()
        if self.path.exists() and self.path.is_symlink():
            raise ValueError("memory path must not be a symlink")
        resolved = self.path.resolve(strict=False)
        if self.workspace is not None:
            try:
                resolved.relative_to(self.workspace)
            except ValueError as exc:
                raise ValueError("memory path must be inside workspace") from exc
        self.path = resolved
        self.max_record_chars = max_record_chars
        self.max_records = max_records
        self.max_file_bytes = max_file_bytes
        self._lock = RLock()

    def add(self, record: MemoryRecord) -> None:
        _validate_record(record, self.max_record_chars)
        with self._lock:
            records = list(self._read_all())
            if any(item.record_id == record.record_id for item in records):
                raise ValueError("memory record_id already exists")
            if len(records) >= self.max_records:
                raise ValueError("memory record limit reached")
            records.append(record)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.path.parent, delete=False) as handle:
                temporary = Path(handle.name)
                for item in records:
                    handle.write(json.dumps(asdict(item), sort_keys=True) + "\n")
            os.replace(temporary, self.path)

    def records(self) -> tuple[MemoryRecord, ...]:
        with self._lock:
            return self._read_all()

    def summary(self, now: datetime | None = None) -> dict[str, int]:
        current = now or datetime.now(UTC)
        records = self._read_all()
        approved = 0
        pending = 0
        expired = 0
        for record in records:
            if record.expires_at is not None and _parse_time(record.expires_at) <= current:
                expired += 1
            elif record.approved:
                approved += 1
            else:
                pending += 1
        return {
            "schema_version": 1,
            "total": len(records),
            "approved": approved,
            "pending": pending,
            "expired": expired,
        }

    def search(
        self,
        query: str,
        *,
        limit: int = 10,
        approved_only: bool = True,
        now: datetime | None = None,
    ) -> tuple[MemoryRecord, ...]:
        if not query.strip():
            raise ValueError("query must be non-empty")
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        tokens = {
            token.lower()
            for token in query.replace("-", " ").split()
            if len(token) >= 2
        }
        if not tokens:
            return ()
        source = self.approved(now) if approved_only else self._read_all()
        scored: list[tuple[int, int, str, MemoryRecord]] = []
        for record in source:
            haystack = f"{record.content} {record.source}".lower()
            score = sum(1 for token in tokens if token in haystack)
            if score > 0:
                scored.append((score, 0 if record.approved else 1, record.record_id, record))
        scored.sort(key=lambda item: (-item[0], item[1], item[2]))
        return tuple(item[3] for item in scored[:limit])

    def approved(self, now: datetime | None = None) -> tuple[MemoryRecord, ...]:
        current = now or datetime.now(UTC)
        return tuple(
            item for item in self._read_all()
            if item.approved and (item.expires_at is None or _parse_time(item.expires_at) > current)
        )

    def prune_expired(self, now: datetime | None = None) -> int:
        current = now or datetime.now(UTC)
        with self._lock:
            records = list(self._read_all())
            kept = [
                item
                for item in records
                if item.expires_at is None or _parse_time(item.expires_at) > current
            ]
            removed = len(records) - len(kept)
            if removed == 0:
                return 0
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.path.parent, delete=False) as handle:
                temporary = Path(handle.name)
                for item in kept:
                    handle.write(json.dumps(asdict(item), sort_keys=True) + "\n")
            os.replace(temporary, self.path)
            return removed

    def delete(self, record_id: str) -> bool:
        with self._lock:
            records = [item for item in self._read_all() if item.record_id != record_id]
            if not self.path.exists():
                return False
            if len(records) == sum(1 for _ in self._read_all()):
                return False
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.path.parent, delete=False) as handle:
                temporary = Path(handle.name)
                for record in records:
                    handle.write(json.dumps(asdict(record), sort_keys=True) + "\n")
            os.replace(temporary, self.path)
            return True

    def _read_all(self) -> tuple[MemoryRecord, ...]:
        if not self.path.exists():
            return ()
        records: list[MemoryRecord] = []
        if not self.path.is_file() or self.path.is_symlink():
            raise ValueError("memory path must be a regular file")
        try:
            if self.path.stat().st_size > self.max_file_bytes:
                raise ValueError("memory file exceeds size limit")
        except OSError as exc:
            raise ValueError("memory file could not be read") from exc
        with self.path.open(encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"memory record at line {line_number} contains invalid JSON"
                    ) from exc
                if not isinstance(data, dict):
                    raise ValueError(  # noqa: TRY004 - persisted data uses one public error type
                        f"memory record at line {line_number} is invalid"
                    )
                try:
                    record = MemoryRecord(**data)
                except TypeError as exc:
                    raise ValueError(f"memory record at line {line_number} is invalid") from exc
                try:
                    _validate_record(record, self.max_record_chars)
                except ValueError as exc:
                    raise ValueError(
                        f"memory record at line {line_number} is invalid: {exc}"
                    ) from exc
                records.append(record)
                if len(records) > self.max_records:
                    raise ValueError("memory record limit exceeded")
        return tuple(records)


def new_memory(content: str, source: str, *, approved: bool = False, confidence: float = 0.5) -> MemoryRecord:
    stamp = datetime.now(UTC).isoformat()
    return MemoryRecord(
        record_id=f"mem-{uuid.uuid4().hex}",
        content=content,
        source=source,
        confidence=confidence,
        created_at=stamp,
        approved=approved,
    )


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _validate_record(record: MemoryRecord, max_record_chars: int) -> None:
    if (
        not isinstance(record.record_id, str)
        or not record.record_id.strip()
        or not isinstance(record.content, str)
        or len(record.content) > max_record_chars
        or not isinstance(record.source, str)
        or not record.source.strip()
    ):
        raise ValueError("record identity, content, or source is invalid")
    if isinstance(record.confidence, bool) or not isinstance(record.confidence, (int, float)):
        raise ValueError("confidence must be between zero and one")  # noqa: TRY004
    try:
        confidence = float(record.confidence)
    except (OverflowError, ValueError) as exc:
        raise ValueError("confidence must be between zero and one") from exc
    if not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
        raise ValueError("confidence must be between zero and one")
    if not isinstance(record.approved, bool):
        raise ValueError("approved must be a boolean")  # noqa: TRY004
    try:
        _parse_time(record.created_at)
    except (TypeError, ValueError) as exc:
        raise ValueError("created_at must be an ISO-8601 timestamp") from exc
    if record.expires_at is not None:
        if not isinstance(record.expires_at, str) or not record.expires_at.strip():
            raise ValueError("expires_at must be an ISO-8601 timestamp")
        try:
            _parse_time(record.expires_at)
        except (TypeError, ValueError) as exc:
            raise ValueError("expires_at must be an ISO-8601 timestamp") from exc
