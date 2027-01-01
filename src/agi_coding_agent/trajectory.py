"""Privacy-minimized trajectory storage and deterministic failure mining."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any, Literal

from .execution import ExecutionReport
from .tracing import redact

Status = Literal["passed", "failed", "error", "cancelled", "planned"]
VALID_STATUSES = {"passed", "failed", "error", "cancelled", "planned"}
_HEX_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_SECRET_KEY = re.compile(r"(?i)(api[_-]?key|token|secret|password|authorization)")
MAX_TRAJECTORY_BYTES = 5_000_000


class TrajectoryError(ValueError):
    """Raised when a trajectory record or store is invalid."""


@dataclass(frozen=True)
class TrajectoryRecord:
    record_id: str
    task_id: str
    provider: str
    model: str
    status: Status
    failure_code: str | None
    steps: int
    tokens_used: int
    prompt_sha256: str
    output_sha256: str
    metadata: tuple[tuple[str, str], ...] = ()

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> TrajectoryRecord:
        required = (
            "record_id",
            "task_id",
            "provider",
            "model",
            "status",
            "failure_code",
            "steps",
            "tokens_used",
            "prompt_sha256",
            "output_sha256",
        )
        if any(key not in payload for key in required):
            raise TrajectoryError("trajectory record is missing required fields")
        raw_metadata = payload.get("metadata", {})
        if not isinstance(raw_metadata, dict) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in raw_metadata.items()
        ):
            raise TrajectoryError("metadata must be a map of strings")
        record = cls(
            record_id=_str_field(payload, "record_id"),
            task_id=_str_field(payload, "task_id"),
            provider=_str_field(payload, "provider"),
            model=_str_field(payload, "model"),
            status=_status_field(payload.get("status")),
            failure_code=_optional_str(payload.get("failure_code")),
            steps=_nonnegative_int(payload.get("steps"), "steps"),
            tokens_used=_nonnegative_int(payload.get("tokens_used"), "tokens_used"),
            prompt_sha256=_hash_field(payload.get("prompt_sha256"), "prompt_sha256"),
            output_sha256=_hash_field(payload.get("output_sha256"), "output_sha256"),
            metadata=tuple(sorted(raw_metadata.items())),
        )
        _validate_record(record)
        return record

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_id": self.record_id,
            "task_id": self.task_id,
            "provider": self.provider,
            "model": self.model,
            "status": self.status,
            "failure_code": self.failure_code,
            "steps": self.steps,
            "tokens_used": self.tokens_used,
            "prompt_sha256": self.prompt_sha256,
            "output_sha256": self.output_sha256,
            "metadata": {key: value for key, value in self.metadata},
        }


def create_record(
    *,
    task_id: str,
    provider: str,
    model: str,
    status: Status,
    failure_code: str | None = None,
    steps: int = 0,
    tokens_used: int = 0,
    prompt: str = "",
    output: str = "",
    metadata: dict[str, str] | None = None,
) -> TrajectoryRecord:
    clean_metadata: dict[str, str] = {}
    for raw_key, raw_value in (metadata or {}).items():
        if not isinstance(raw_key, str) or not isinstance(raw_value, str):
            raise TrajectoryError("metadata keys and values must be strings")
        if not raw_key or len(raw_key) > 64 or len(raw_value) > 256:
            raise TrajectoryError("metadata entries are too large")
        key = redact(raw_key, 64)
        value = "[REDACTED]" if _SECRET_KEY.search(raw_key) else redact(raw_value, 256)
        clean_metadata[key] = value
    if len(clean_metadata) > 32:
        raise TrajectoryError("metadata exceeds entry limit")
    record = TrajectoryRecord(
        record_id="pending",
        task_id=task_id.strip(),
        provider=provider.strip(),
        model=model.strip(),
        status=status,
        failure_code=redact(failure_code.strip()) if failure_code is not None else None,
        steps=steps,
        tokens_used=tokens_used,
        prompt_sha256=hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        output_sha256=hashlib.sha256(output.encode("utf-8")).hexdigest(),
        metadata=tuple(sorted(clean_metadata.items())),
    )
    _validate_record(record, ignore_id=True)
    return _with_id(record)


def _record_id(record: TrajectoryRecord) -> str:
    payload = {
        "task_id": record.task_id,
        "provider": record.provider,
        "model": record.model,
        "status": record.status,
        "failure_code": record.failure_code,
        "steps": record.steps,
        "tokens_used": record.tokens_used,
        "prompt_sha256": record.prompt_sha256,
        "output_sha256": record.output_sha256,
        "metadata": [list(item) for item in record.metadata],
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
    return f"trj-{digest[:32]}"


def _with_id(record: TrajectoryRecord) -> TrajectoryRecord:
    return TrajectoryRecord(
        _record_id(record),
        record.task_id,
        record.provider,
        record.model,
        record.status,
        record.failure_code,
        record.steps,
        record.tokens_used,
        record.prompt_sha256,
        record.output_sha256,
        record.metadata,
    )


def _validate_record(record: TrajectoryRecord, *, ignore_id: bool = False) -> None:
    for name in ("task_id", "provider", "model"):
        value = getattr(record, name)
        if not value or len(value) > 128 or any(ord(char) < 32 for char in value):
            raise TrajectoryError(f"{name} must be a bounded non-empty string")
    if record.status not in VALID_STATUSES:
        raise TrajectoryError("status is invalid")
    if record.failure_code is not None and (
        not record.failure_code or len(record.failure_code) > 128
    ):
        raise TrajectoryError("failure_code must be a bounded non-empty string")
    if record.status == "passed" and record.failure_code is not None:
        raise TrajectoryError("passed records must not have a failure_code")
    for name in ("steps", "tokens_used"):
        value = getattr(record, name)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise TrajectoryError(f"{name} must be a non-negative integer")
    for name in ("prompt_sha256", "output_sha256"):
        value = getattr(record, name)
        if not isinstance(value, str) or not _HEX_PATTERN.fullmatch(value):
            raise TrajectoryError(f"{name} must be a sha256 hex digest")
    if len(record.metadata) > 32:
        raise TrajectoryError("metadata exceeds entry limit")
    for key, value in record.metadata:
        if not isinstance(key, str) or not isinstance(value, str) or not key or len(key) > 64:
            raise TrajectoryError("metadata is invalid")
        if len(value) > 256:
            raise TrajectoryError("metadata value is too large")
    if not ignore_id and record.record_id != _record_id(record):
        raise TrajectoryError("record_id does not match record content")


def _str_field(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str):
        raise TrajectoryError(f"{key} must be a string")
    return value


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TrajectoryError("failure_code must be a string or null")
    return value


def _status_field(value: Any) -> Status:
    if not isinstance(value, str) or value not in VALID_STATUSES:
        raise TrajectoryError("status is invalid")
    return value  # type: ignore[return-value]


def _nonnegative_int(value: Any, name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise TrajectoryError(f"{name} must be a non-negative integer")
    return value


def _hash_field(value: Any, name: str) -> str:
    if not isinstance(value, str) or not _HEX_PATTERN.fullmatch(value):
        raise TrajectoryError(f"{name} must be a sha256 hex digest")
    return value


class TrajectoryStore:
    """Append-only JSONL store of hashed, redacted trajectory metadata."""

    def __init__(
        self,
        path: Path,
        *,
        workspace: Path | None = None,
        max_records: int = 10_000,
    ) -> None:
        if max_records < 1:
            raise TrajectoryError("max_records must be positive")
        self.workspace = workspace.expanduser().resolve(strict=True) if workspace is not None else None
        if self.workspace is not None and not self.workspace.is_dir():
            raise TrajectoryError("workspace must be a directory")
        raw = path.expanduser()
        if raw.exists() and raw.is_symlink():
            raise TrajectoryError("trajectory path must not be a symlink")
        resolved = raw.resolve(strict=False)
        if self.workspace is not None:
            try:
                resolved.relative_to(self.workspace)
            except ValueError as exc:
                raise TrajectoryError("trajectory path must be inside workspace") from exc
        self.path = resolved
        self.max_records = max_records
        self._lock = RLock()

    def add(self, record: TrajectoryRecord) -> None:
        _validate_record(record)
        with self._lock:
            records = list(self.records())
            if any(item.record_id == record.record_id for item in records):
                raise TrajectoryError("trajectory record_id already exists")
            if len(records) >= self.max_records:
                raise TrajectoryError("trajectory record limit reached")
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.path.parent, delete=False) as handle:
                temporary = Path(handle.name)
                for item in (*records, record):
                    handle.write(json.dumps(item.to_dict(), sort_keys=True) + "\n")
            os.replace(temporary, self.path)

    def records(self) -> tuple[TrajectoryRecord, ...]:
        if not self.path.exists():
            return ()
        if not self.path.is_file() or self.path.is_symlink():
            raise TrajectoryError("trajectory path must be a regular file")
        try:
            if self.path.stat().st_size > MAX_TRAJECTORY_BYTES:
                raise TrajectoryError("trajectory file exceeds size limit")
        except OSError as exc:
            raise TrajectoryError("trajectory file could not be read") from exc
        records: list[TrajectoryRecord] = []
        try:
            with self.path.open(encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError as exc:
                        raise TrajectoryError("trajectory file contains invalid JSON") from exc
                    if not isinstance(data, dict):
                        raise TrajectoryError("trajectory file must contain JSON objects")
                    records.append(TrajectoryRecord.from_dict(data))
        except TrajectoryError:
            raise
        except (OSError, UnicodeDecodeError) as exc:
            raise TrajectoryError("trajectory file could not be read") from exc
        return tuple(records)

    def failed(self) -> tuple[TrajectoryRecord, ...]:
        return tuple(record for record in self.records() if record.status != "passed")

    def summary(self) -> dict[str, Any]:
        records = self.records()
        counts: dict[str, int] = {}
        failures: dict[str, int] = {}
        for record in records:
            counts[record.status] = counts.get(record.status, 0) + 1
            if record.status != "passed":
                key = record.failure_code or record.status
                failures[key] = failures.get(key, 0) + 1
        return {
            "schema_version": 1,
            "total": len(records),
            "status_counts": dict(sorted(counts.items())),
            "failure_counts": dict(sorted(failures.items())),
        }


def records_from_execution_report(
    report: ExecutionReport,
    *,
    provider: str,
    model: str,
) -> tuple[TrajectoryRecord, ...]:
    records: list[TrajectoryRecord] = []
    for case in report.cases:
        if case.resolved:
            status: Status = "passed"
            failure_code = None
        elif case.failure_code is not None:
            status = "error"
            failure_code = case.failure_code
        else:
            status = "failed"
            failure_code = "unresolved"
        metadata = {
            "checks": str(len(case.checks)),
            "safety_violations": str(case.safety_violations),
            "cost_usd": f"{case.cost_usd:.6f}",
        }
        if case.regressed is not None:
            metadata["regressed"] = "true" if case.regressed else "false"
        records.append(
            create_record(
                task_id=case.task_id,
                provider=provider,
                model=model,
                status=status,
                failure_code=failure_code,
                steps=case.steps,
                tokens_used=case.tokens_used,
                metadata=metadata,
            )
        )
    return tuple(records)


def records_from_verified_result(
    result: Any,
    *,
    task_id: str,
    provider: str,
    model: str,
) -> tuple[TrajectoryRecord, ...]:
    """Convert a verified-run result into redacted per-attempt trajectory records."""
    records: list[TrajectoryRecord] = []
    for attempt in result.attempts:
        if attempt.verification_passed:
            status: Status = "passed"
            failure_code = None
        elif attempt.error is not None:
            status = "error"
            failure_code = attempt.error
        else:
            status = "failed"
            failure_code = "verification_failed"
        metadata = {
            "attempt": str(attempt.attempt),
            "checks": str(len(attempt.checks)),
            "restored": "true" if result.restored else "false",
            "cost_usd": f"{attempt.cost_usd:.6f}",
        }
        records.append(
            create_record(
                task_id=task_id,
                provider=provider,
                model=model,
                status=status,
                failure_code=failure_code,
                steps=attempt.steps,
                tokens_used=attempt.tokens_used,
                metadata=metadata,
            )
        )
    return tuple(records)


def records_from_best_of_n_result(
    result: Any,
    *,
    task_id: str,
    provider: str,
    model: str,
) -> tuple[TrajectoryRecord, ...]:
    """Convert best-of-N samples into redacted trajectory records."""
    records: list[TrajectoryRecord] = []
    for sample in result.samples:
        if sample.passed:
            status: Status = "passed"
            failure_code = None
        elif sample.error is not None:
            status = "error"
            failure_code = sample.error
        else:
            status = "failed"
            failure_code = "verification_failed"
        metadata = {
            "attempt": str(sample.sample_index),
            "checks": str(len(sample.checks)),
            "restored": "true" if result.restored else "false",
            "cost_usd": f"{sample.cost_usd:.6f}",
        }
        records.append(
            create_record(
                task_id=task_id,
                provider=provider,
                model=model,
                status=status,
                failure_code=failure_code,
                steps=sample.steps,
                tokens_used=sample.tokens_used,
                metadata=metadata,
            )
        )
    return tuple(records)


@dataclass(frozen=True)
class FailureCluster:
    failure_key: str
    count: int
    task_ids: tuple[str, ...]
    providers: tuple[str, ...]
    models: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "failure_key": self.failure_key,
            "count": self.count,
            "task_ids": list(self.task_ids),
            "providers": list(self.providers),
            "models": list(self.models),
        }


@dataclass(frozen=True)
class SkillCandidate:
    candidate_id: str
    failure_key: str
    support: int
    summary: str
    suggested_permissions: tuple[str, ...]
    evaluation_refs: tuple[str, ...]
    requires_approval: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "failure_key": self.failure_key,
            "support": self.support,
            "summary": self.summary,
            "suggested_permissions": list(self.suggested_permissions),
            "evaluation_refs": list(self.evaluation_refs),
            "requires_approval": self.requires_approval,
        }


@dataclass(frozen=True)
class FailureMiningReport:
    schema_version: int
    total_records: int
    failed_records: int
    clusters: tuple[FailureCluster, ...]
    candidates: tuple[SkillCandidate, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "total_records": self.total_records,
            "failed_records": self.failed_records,
            "clusters": [cluster.to_dict() for cluster in self.clusters],
            "candidates": [candidate.to_dict() for candidate in self.candidates],
        }

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return cleaned[:46] or "unknown"


def mine_failures(
    records: tuple[TrajectoryRecord, ...],
    *,
    min_support: int = 2,
    max_task_refs: int = 20,
) -> FailureMiningReport:
    if min_support < 1 or max_task_refs < 1:
        raise TrajectoryError("mining limits must be positive")
    for record in records:
        _validate_record(record)
    groups: dict[str, list[TrajectoryRecord]] = {}
    failed_records = 0
    for record in records:
        if record.status == "passed":
            continue
        failed_records += 1
        key = record.failure_code or record.status
        groups.setdefault(key, []).append(record)
    clusters: list[FailureCluster] = []
    for key, items in sorted(groups.items(), key=lambda pair: (-len(pair[1]), pair[0])):
        task_ids = tuple(sorted({item.task_id for item in items})[:max_task_refs])
        clusters.append(
            FailureCluster(
                failure_key=key,
                count=len(items),
                task_ids=task_ids,
                providers=tuple(sorted({item.provider for item in items})),
                models=tuple(sorted({item.model for item in items})),
            )
        )
    candidates: list[SkillCandidate] = []
    used_ids: set[str] = set()
    for cluster in clusters:
        if cluster.count < min_support:
            continue
        base_id = f"skill-candidate-{_slug(cluster.failure_key)}"
        candidate_id = base_id
        suffix = 2
        while candidate_id in used_ids:
            candidate_id = f"{base_id}-{suffix}"
            suffix += 1
        used_ids.add(candidate_id)
        candidates.append(
            SkillCandidate(
                candidate_id=candidate_id,
                failure_key=cluster.failure_key,
                support=cluster.count,
                summary=(
                    f"Propose a bounded, approval-gated verification or recovery skill "
                    f"for repeated {cluster.failure_key} failures ({cluster.count} records)."
                ),
                suggested_permissions=("workspace-read",),
                evaluation_refs=tuple(f"eval:{task_id}" for task_id in cluster.task_ids),
            )
        )
    return FailureMiningReport(
        schema_version=1,
        total_records=len(records),
        failed_records=failed_records,
        clusters=tuple(clusters),
        candidates=tuple(candidates),
    )
