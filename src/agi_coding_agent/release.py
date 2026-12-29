"""Offline verification for release manifests, artifacts, and approvals."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

PACKAGE_NAME = "open-agi-coding-agent"
MANIFEST_FILENAME = "release-manifest.json"
CHECKSUMS_FILENAME = "SHA256SUMS"
SIGSTORE_SUFFIX = ".sigstore.json"
REQUIRED_GATES: tuple[str, ...] = (
    "lint",
    "type_check",
    "tests",
    "cli_smoke",
    "benchmark",
    "reproducible_build",
    "security_review",
    "dependency_review",
    "capability_review",
)

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$")
_CHECKSUM_LINE = re.compile(r"^([0-9a-f]{64})  ([^/\\]+)$")


class ReleaseGateError(ValueError):
    """Raised when release evidence, artifacts, or approval fail a gate."""


@dataclass(frozen=True)
class Artifact:
    name: str
    sha256: str
    size: int

    def to_dict(self) -> dict[str, object]:
        return {"name": self.name, "sha256": self.sha256, "size": self.size}


@dataclass(frozen=True)
class ReleaseManifest:
    schema_version: int
    package: str
    version: str
    source_commit: str
    source_date_epoch: int
    reproducible: bool
    artifacts: tuple[Artifact, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "package": self.package,
            "version": self.version,
            "source_commit": self.source_commit,
            "source_date_epoch": self.source_date_epoch,
            "reproducible": self.reproducible,
            "artifacts": [artifact.to_dict() for artifact in self.artifacts],
        }

    @classmethod
    def from_dict(cls, payload: object) -> ReleaseManifest:
        data = _require_object(payload, "manifest")
        schema_version = _require_int(data.get("schema_version"), "schema_version")
        if schema_version != 1:
            raise ReleaseGateError("unsupported manifest schema_version")
        package = _require_nonblank_str(data.get("package"), "package")
        if package != PACKAGE_NAME:
            raise ReleaseGateError("manifest package does not match this project")
        version = _require_nonblank_str(data.get("version"), "version")
        if not _VERSION.fullmatch(version):
            raise ReleaseGateError("manifest version is invalid")
        source_commit = validate_git_commit(_require_str(data.get("source_commit"), "source_commit"))
        source_date_epoch = _require_int(data.get("source_date_epoch"), "source_date_epoch")
        if source_date_epoch < 0:
            raise ReleaseGateError("source_date_epoch must be non-negative")
        reproducible = data.get("reproducible")
        if reproducible is not True:
            raise ReleaseGateError("manifest must record reproducible builds")
        raw_artifacts = data.get("artifacts")
        if not isinstance(raw_artifacts, list) or not raw_artifacts:
            raise ReleaseGateError("manifest artifacts must be a non-empty list")
        artifacts = tuple(_artifact_from_dict(item, version) for item in raw_artifacts)
        names = [artifact.name for artifact in artifacts]
        if names != sorted(names) or len(set(names)) != len(names):
            raise ReleaseGateError("manifest artifacts must be sorted with unique names")
        wheels = [name for name in names if name.endswith(".whl")]
        sdists = [name for name in names if name.endswith(".tar.gz")]
        expected_wheel_prefix = f"open_agi_coding_agent-{version}-"
        expected_sdist = f"open_agi_coding_agent-{version}.tar.gz"
        if (
            len(wheels) != 1
            or len(sdists) != 1
            or len(wheels) + len(sdists) != len(names)
            or not wheels[0].startswith(expected_wheel_prefix)
            or sdists[0] != expected_sdist
        ):
            raise ReleaseGateError("manifest artifacts must contain one wheel and one matching sdist")
        return cls(
            schema_version,
            package,
            version,
            source_commit,
            source_date_epoch,
            True,
            artifacts,
        )


def validate_git_commit(value: str) -> str:
    if not isinstance(value, str) or not _COMMIT.fullmatch(value):
        raise ReleaseGateError("commit must be a 40-character lowercase hex SHA")
    return value


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise ReleaseGateError(f"cannot read artifact: {path.name}") from exc
    return digest.hexdigest()


def collect_artifacts(directory: Path) -> tuple[Artifact, ...]:
    if not directory.exists() or not directory.is_dir() or directory.is_symlink():
        raise ReleaseGateError("distribution directory must be an existing directory")
    files: list[Path] = []
    for path in sorted(directory.iterdir()):
        if path.is_symlink() or not path.is_file():
            raise ReleaseGateError(f"unexpected non-regular file in distribution directory: {path.name}")
        if not (path.name.endswith(".whl") or path.name.endswith(".tar.gz")):
            raise ReleaseGateError(f"unexpected artifact in distribution directory: {path.name}")
        files.append(path)
    wheels = [path for path in files if path.name.endswith(".whl")]
    sdists = [path for path in files if path.name.endswith(".tar.gz")]
    if len(wheels) != 1 or len(sdists) != 1:
        raise ReleaseGateError("distribution directory must contain one wheel and one sdist")
    return tuple(
        Artifact(path.name, sha256_file(path), path.stat().st_size) for path in sorted(files, key=lambda p: p.name)
    )


def write_checksums(artifacts: tuple[Artifact, ...], path: Path) -> None:
    if not artifacts:
        raise ReleaseGateError("cannot write checksums for an empty artifact list")
    ordered = sorted(artifacts, key=lambda item: item.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(f"{artifact.sha256}  {artifact.name}\n" for artifact in ordered),
        encoding="utf-8",
    )


def write_manifest(manifest: ReleaseManifest, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(manifest.to_dict(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def compare_builds(first: Path, second: Path) -> tuple[Artifact, ...]:
    left = collect_artifacts(first)
    right = collect_artifacts(second)
    left_map = {artifact.name: (artifact.sha256, artifact.size) for artifact in left}
    right_map = {artifact.name: (artifact.sha256, artifact.size) for artifact in right}
    if left_map != right_map:
        raise ReleaseGateError("reproducible build comparison found differing artifacts")
    return left


def verify_manifest(
    manifest_path: Path,
    dist_dir: Path,
    expected_commit: str | None = None,
) -> ReleaseManifest:
    if dist_dir.is_symlink() or not dist_dir.is_dir():
        raise ReleaseGateError("distribution directory must be a regular directory")
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ReleaseGateError("manifest must be a regular file")
    manifest = ReleaseManifest.from_dict(_load_json_object(manifest_path, "manifest"))
    if (
        expected_commit is not None
        and validate_git_commit(expected_commit) != manifest.source_commit
    ):
        raise ReleaseGateError("manifest source_commit does not match expected commit")

    artifact_names = {artifact.name for artifact in manifest.artifacts}
    allowed_base = artifact_names | {CHECKSUMS_FILENAME}
    manifest_inside = manifest_path.resolve().parent == dist_dir.resolve()
    if manifest_inside:
        allowed_base = allowed_base | {manifest_path.name}

    actual_names: set[str] = set()
    for entry in dist_dir.iterdir():
        if entry.is_symlink() or not entry.is_file():
            raise ReleaseGateError(f"unexpected entry in distribution directory: {entry.name}")
        name = entry.name
        if name.endswith(SIGSTORE_SUFFIX):
            base = name[: -len(SIGSTORE_SUFFIX)]
            if base not in allowed_base:
                raise ReleaseGateError(f"unexpected Sigstore bundle: {name}")
        elif name not in allowed_base:
            raise ReleaseGateError(f"unexpected file in distribution directory: {name}")
        actual_names.add(name)

    required_names = set(allowed_base)
    missing = sorted(required_names - actual_names)
    if missing:
        raise ReleaseGateError(f"missing release file: {missing[0]}")

    checksums = _read_checksums(dist_dir / CHECKSUMS_FILENAME)
    expected_checksums = {artifact.name: artifact.sha256 for artifact in manifest.artifacts}
    if checksums != expected_checksums:
        raise ReleaseGateError("SHA256SUMS does not match the release manifest")

    for artifact in manifest.artifacts:
        path = dist_dir / artifact.name
        if path.stat().st_size != artifact.size:
            raise ReleaseGateError(f"artifact size mismatch: {artifact.name}")
        if sha256_file(path) != artifact.sha256:
            raise ReleaseGateError(f"artifact digest mismatch: {artifact.name}")
    return manifest


def verify_approval(path: Path, manifest: ReleaseManifest) -> None:
    if path.is_symlink() or not path.is_file():
        raise ReleaseGateError("approval record must be a regular file")
    data = _load_json_object(path, "approval")
    if _require_int(data.get("schema_version"), "approval schema_version") != 1:
        raise ReleaseGateError("unsupported approval schema_version")
    if _require_nonblank_str(data.get("package"), "approval package") != manifest.package:
        raise ReleaseGateError("approval package does not match manifest")
    if _require_nonblank_str(data.get("version"), "approval version") != manifest.version:
        raise ReleaseGateError("approval version does not match manifest")
    if _require_nonblank_str(data.get("source_commit"), "approval source_commit") != manifest.source_commit:
        raise ReleaseGateError("approval source_commit does not match manifest")
    _require_nonblank_str(data.get("approved_by"), "approved_by")
    approved_at = _require_nonblank_str(data.get("approved_at"), "approved_at")
    try:
        parsed = datetime.fromisoformat(approved_at)
    except ValueError as exc:
        raise ReleaseGateError("approved_at must be ISO-8601") from exc
    if parsed.tzinfo is None:
        raise ReleaseGateError("approved_at must include a timezone")

    gates = data.get("gates")
    if not isinstance(gates, dict):
        raise ReleaseGateError("approval gates must be an object")
    if set(gates) != set(REQUIRED_GATES):
        raise ReleaseGateError("approval must list exactly the required gates")
    for gate in REQUIRED_GATES:
        entry = gates.get(gate)
        if not isinstance(entry, dict):
            raise ReleaseGateError(f"approval gate must be an object: {gate}")
        if entry.get("status") != "passed":
            raise ReleaseGateError(f"approval gate is not passed: {gate}")
        _require_nonblank_str(entry.get("evidence"), f"gate evidence: {gate}")

    risks = data.get("known_risks")
    if not isinstance(risks, list) or not risks:
        raise ReleaseGateError("approval known_risks must be a non-empty list")
    for item in risks:
        _require_nonblank_str(item, "known_risks entry")
    _require_nonblank_str(data.get("rollback_plan"), "rollback_plan")
    _require_nonblank_str(data.get("migration_notes"), "migration_notes")


def _artifact_from_dict(payload: object, version: str) -> Artifact:
    data = _require_object(payload, "artifact")
    name = _require_nonblank_str(data.get("name"), "artifact name")
    if Path(name).name != name or "/" in name or "\\" in name or name in {".", ".."}:
        raise ReleaseGateError("artifact name must be a safe basename")
    sha256 = _require_str(data.get("sha256"), "artifact sha256")
    if not _HEX64.fullmatch(sha256):
        raise ReleaseGateError("artifact sha256 must be 64 lowercase hex characters")
    size = _require_int(data.get("size"), "artifact size")
    if size < 0:
        raise ReleaseGateError("artifact size must be non-negative")
    if not (
        name == f"open_agi_coding_agent-{version}.tar.gz"
        or (name.startswith(f"open_agi_coding_agent-{version}-") and name.endswith(".whl"))
    ):
        raise ReleaseGateError("artifact name does not match package version")
    return Artifact(name, sha256, size)


def _load_json_object(path: Path, label: str) -> dict[str, object]:
    try:
        raw = path.read_text(encoding="utf-8")
        parsed: object = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReleaseGateError(f"cannot parse {label} JSON") from exc
    return _require_object(parsed, label)


def _require_object(value: object, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ReleaseGateError(f"{label} must be a JSON object")
    return value


def _require_str(value: object, label: str) -> str:
    if not isinstance(value, str):
        raise ReleaseGateError(f"{label} must be a string")
    return value


def _require_nonblank_str(value: object, label: str) -> str:
    text = _require_str(value, label)
    if not text.strip():
        raise ReleaseGateError(f"{label} must not be blank")
    return text


def _require_int(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ReleaseGateError(f"{label} must be an integer")
    return value


def _read_checksums(path: Path) -> dict[str, str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise ReleaseGateError("cannot read SHA256SUMS") from exc
    checksums: dict[str, str] = {}
    for line in lines:
        match = _CHECKSUM_LINE.fullmatch(line)
        if match is None or match.group(2) in checksums:
            raise ReleaseGateError("SHA256SUMS contains an invalid or duplicate line")
        checksums[match.group(2)] = match.group(1)
    if not checksums:
        raise ReleaseGateError("SHA256SUMS must not be empty")
    return checksums
