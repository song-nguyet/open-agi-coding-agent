"""Explicitly approved, provenance-aware local memory."""

from __future__ import annotations

import json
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
    ) -> None:
        if max_record_chars < 1 or max_records < 1:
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
        self._lock = RLock()

    def add(self, record: MemoryRecord) -> None:
        if not record.record_id or not record.source or len(record.content) > self.max_record_chars:
            raise ValueError("memory record is invalid or too large")
        if not 0.0 <= record.confidence <= 1.0:
            raise ValueError("confidence must be between zero and one")
        if record.expires_at is not None:
            if not isinstance(record.expires_at, str) or not record.expires_at.strip():
                raise ValueError("expires_at must be an ISO-8601 timestamp")
            try:
                _parse_time(record.expires_at)
            except ValueError as exc:
                raise ValueError("expires_at must be an ISO-8601 timestamp") from exc
        try:
            _parse_time(record.created_at)
        except (TypeError, ValueError) as exc:
            raise ValueError("created_at must be an ISO-8601 timestamp") from exc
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

    def approved(self, now: datetime | None = None) -> tuple[MemoryRecord, ...]:
        current = now or datetime.now(UTC)
        return tuple(
            item for item in self._read_all()
            if item.approved and (item.expires_at is None or _parse_time(item.expires_at) > current)
        )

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
        with self.path.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError("memory file contains invalid JSON") from exc
                if not isinstance(data, dict):
                    raise TypeError("memory file must contain JSON objects")
                try:
                    records.append(MemoryRecord(**data))
                except TypeError as exc:
                    raise ValueError("memory record is invalid") from exc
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
