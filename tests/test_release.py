import json
from pathlib import Path

import pytest

from agi_coding_agent.release import (
    CHECKSUMS_FILENAME,
    MANIFEST_FILENAME,
    PACKAGE_NAME,
    REQUIRED_GATES,
    Artifact,
    ReleaseGateError,
    ReleaseManifest,
    collect_artifacts,
    compare_builds,
    sha256_file,
    validate_git_commit,
    verify_approval,
    verify_manifest,
    write_checksums,
    write_manifest,
)

COMMIT = "a" * 40
VERSION = "0.1.0.dev0"


def _manifest(artifacts: tuple[Artifact, ...], **overrides) -> ReleaseManifest:
    values = {
        "schema_version": 1,
        "package": PACKAGE_NAME,
        "version": VERSION,
        "source_commit": COMMIT,
        "source_date_epoch": 1_700_000_000,
        "reproducible": True,
        "artifacts": artifacts,
    }
    values.update(overrides)
    return ReleaseManifest(**values)


def make_dist(tmp_path: Path, version: str = VERSION) -> Path:
    dist = tmp_path / "dist"
    dist.mkdir(parents=True)
    (dist / f"open_agi_coding_agent-{version}-py3-none-any.whl").write_bytes(b"wheel-bytes")
    (dist / f"open_agi_coding_agent-{version}.tar.gz").write_bytes(b"sdist-bytes")
    artifacts = collect_artifacts(dist)
    manifest = _manifest(artifacts, version=version)
    write_manifest(manifest, dist / MANIFEST_FILENAME)
    write_checksums(artifacts, dist / CHECKSUMS_FILENAME)
    return dist


def _approval_payload(manifest: ReleaseManifest) -> dict[str, object]:
    return {
        "schema_version": 1,
        "package": manifest.package,
        "version": manifest.version,
        "source_commit": manifest.source_commit,
        "approved_by": "maintainer@example.com",
        "approved_at": "2026-12-29T12:00:00+00:00",
        "gates": {
            gate: {"status": "passed", "evidence": f"https://example.test/evidence/{gate}"}
            for gate in REQUIRED_GATES
        },
        "known_risks": ["Planning-smoke benchmark does not execute repository tasks."],
        "rollback_plan": "docs/release/migration-and-rollback.md",
        "migration_notes": "docs/release/migration-and-rollback.md",
    }


def test_manifest_round_trip_and_checksums_are_deterministic(tmp_path: Path) -> None:
    dist = make_dist(tmp_path)
    manifest = verify_manifest(dist / MANIFEST_FILENAME, dist)
    assert ReleaseManifest.from_dict(manifest.to_dict()) == manifest
    assert [item.name for item in manifest.artifacts] == sorted(item.name for item in manifest.artifacts)
    first_manifest = (dist / MANIFEST_FILENAME).read_bytes()
    first_checksums = (dist / CHECKSUMS_FILENAME).read_text(encoding="utf-8")
    write_manifest(manifest, dist / MANIFEST_FILENAME)
    write_checksums(manifest.artifacts, dist / CHECKSUMS_FILENAME)
    assert (dist / MANIFEST_FILENAME).read_bytes() == first_manifest
    assert (dist / CHECKSUMS_FILENAME).read_text(encoding="utf-8") == first_checksums
    lines = first_checksums.splitlines()
    assert len(lines) == 2
    names = [line.split("  ", 1)[1] for line in lines]
    assert names == sorted(names)
    assert all(len(line.split("  ", 1)[0]) == 64 for line in lines)


@pytest.mark.parametrize(
    "overrides",
    [
        {"schema_version": 2},
        {"source_commit": "not-a-commit"},
        {"source_date_epoch": -1},
        {"source_date_epoch": "1700"},
        {"reproducible": False},
        {"package": "other-package"},
        {"version": ""},
        {"artifacts": ()},
    ],
)
def test_manifest_from_dict_rejects_invalid_values(overrides) -> None:
    base = _manifest(())
    payload = base.to_dict()
    payload.update(overrides)
    with pytest.raises(ReleaseGateError):
        ReleaseManifest.from_dict(payload)


def test_manifest_rejects_duplicate_and_traversal_artifacts() -> None:
    valid_wheel = Artifact(f"open_agi_coding_agent-{VERSION}-py3-none-any.whl", "b" * 64, 1)
    valid_sdist = Artifact(f"open_agi_coding_agent-{VERSION}.tar.gz", "c" * 64, 1)
    with pytest.raises(ReleaseGateError):
        ReleaseManifest.from_dict(_manifest((valid_wheel, valid_wheel)).to_dict())
    traversal = Artifact("../escape.whl", "d" * 64, 1)
    with pytest.raises(ReleaseGateError):
        ReleaseManifest.from_dict(_manifest((traversal, valid_sdist)).to_dict())
    with pytest.raises(ReleaseGateError):
        validate_git_commit("ABC")
    assert validate_git_commit(COMMIT) == COMMIT


def test_verify_manifest_rejects_malformed_json_and_non_object(tmp_path: Path) -> None:
    dist = make_dist(tmp_path)
    (dist / MANIFEST_FILENAME).write_text("{broken", encoding="utf-8")
    with pytest.raises(ReleaseGateError):
        verify_manifest(dist / MANIFEST_FILENAME, dist)
    (dist / MANIFEST_FILENAME).write_text("[]", encoding="utf-8")
    with pytest.raises(ReleaseGateError):
        verify_manifest(dist / MANIFEST_FILENAME, dist)


def test_verify_manifest_detects_tampered_or_missing_artifact(tmp_path: Path) -> None:
    dist = make_dist(tmp_path)
    wheel = dist / f"open_agi_coding_agent-{VERSION}-py3-none-any.whl"
    wheel.write_bytes(b"tampered")
    with pytest.raises(ReleaseGateError):
        verify_manifest(dist / MANIFEST_FILENAME, dist)
    wheel.write_bytes(b"wheel-bytes")
    wheel.unlink()
    with pytest.raises(ReleaseGateError):
        verify_manifest(dist / MANIFEST_FILENAME, dist)


def test_verify_manifest_detects_unexpected_hidden_and_symlink_files(tmp_path: Path) -> None:
    dist = make_dist(tmp_path)
    hidden = dist / ".hidden"
    hidden.write_text("x", encoding="utf-8")
    with pytest.raises(ReleaseGateError):
        verify_manifest(dist / MANIFEST_FILENAME, dist)
    hidden.unlink()
    outside = tmp_path / "outside"
    outside.write_bytes(b"outside")
    link = dist / "extra.txt"
    link.symlink_to(outside)
    with pytest.raises(ReleaseGateError):
        verify_manifest(dist / MANIFEST_FILENAME, dist)
    link.unlink()
    wheel = dist / f"open_agi_coding_agent-{VERSION}-py3-none-any.whl"
    wheel.unlink()
    wheel.symlink_to(outside)
    with pytest.raises(ReleaseGateError):
        verify_manifest(dist / MANIFEST_FILENAME, dist)


def test_verify_manifest_detects_tampered_checksums_and_commit_mismatch(tmp_path: Path) -> None:
    dist = make_dist(tmp_path)
    (dist / CHECKSUMS_FILENAME).write_text("0" * 64 + "  fake.whl\n", encoding="utf-8")
    with pytest.raises(ReleaseGateError):
        verify_manifest(dist / MANIFEST_FILENAME, dist)
    dist2 = make_dist(tmp_path / "other")
    with pytest.raises(ReleaseGateError):
        verify_manifest(dist2 / MANIFEST_FILENAME, dist2, expected_commit="b" * 40)
    assert verify_manifest(dist2 / MANIFEST_FILENAME, dist2, expected_commit=COMMIT).source_commit == COMMIT


def test_verify_manifest_allows_only_expected_sigstore_companions(tmp_path: Path) -> None:
    dist = make_dist(tmp_path)
    wheel = dist / f"open_agi_coding_agent-{VERSION}-py3-none-any.whl"
    (dist / f"{wheel.name}.sigstore.json").write_text("{}", encoding="utf-8")
    (dist / f"{MANIFEST_FILENAME}.sigstore.json").write_text("{}", encoding="utf-8")
    assert verify_manifest(dist / MANIFEST_FILENAME, dist).version == VERSION
    (dist / "unexpected.txt.sigstore.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ReleaseGateError):
        verify_manifest(dist / MANIFEST_FILENAME, dist)


def test_collect_artifacts_and_compare_builds(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    for root in (first, second):
        root.mkdir()
        (root / f"open_agi_coding_agent-{VERSION}-py3-none-any.whl").write_bytes(b"wheel")
        (root / f"open_agi_coding_agent-{VERSION}.tar.gz").write_bytes(b"sdist")
    artifacts = compare_builds(first, second)
    assert artifacts == collect_artifacts(first)
    assert sha256_file(first / artifacts[0].name) == artifacts[0].sha256
    (second / f"open_agi_coding_agent-{VERSION}-py3-none-any.whl").write_bytes(b"changed")
    with pytest.raises(ReleaseGateError):
        compare_builds(first, second)
    (second / f"open_agi_coding_agent-{VERSION}-py3-none-any.whl").write_bytes(b"wheel")
    (second / "extra.whl").write_bytes(b"extra")
    with pytest.raises(ReleaseGateError):
        compare_builds(first, second)


def test_collect_artifacts_rejects_wrong_files(tmp_path: Path) -> None:
    (tmp_path / "not-a-dist.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ReleaseGateError):
        collect_artifacts(tmp_path)
    (tmp_path / "a.whl").write_bytes(b"x")
    (tmp_path / "b.whl").write_bytes(b"x")
    with pytest.raises(ReleaseGateError):
        collect_artifacts(tmp_path)


def test_verify_approval_accepts_complete_matching_record(tmp_path: Path) -> None:
    dist = make_dist(tmp_path)
    manifest = verify_manifest(dist / MANIFEST_FILENAME, dist)
    approval = tmp_path / "approval.json"
    approval.write_text(json.dumps(_approval_payload(manifest)), encoding="utf-8")
    verify_approval(approval, manifest)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda payload: payload.pop("approved_by"),
        lambda payload: payload.update(approved_by="   "),
        lambda payload: payload.update(approved_at=""),
        lambda payload: payload.update(approved_at="not-a-date"),
        lambda payload: payload.update(approved_at="2026-12-29T12:00:00"),
        lambda payload: payload.update(schema_version=2),
        lambda payload: payload.update(package="other"),
        lambda payload: payload.update(version="9.9.9"),
        lambda payload: payload.update(source_commit="b" * 40),
        lambda payload: payload.update(known_risks=[]),
        lambda payload: payload.update(known_risks=["   "]),
        lambda payload: payload.update(rollback_plan=""),
        lambda payload: payload.update(migration_notes="  "),
        lambda payload: payload["gates"].pop("tests"),
        lambda payload: payload["gates"].update(tests={"status": "pending", "evidence": "x"}),
        lambda payload: payload["gates"].update(tests={"status": "passed", "evidence": "   "}),
        lambda payload: payload["gates"].update(tests="passed"),
        lambda payload: payload["gates"].update(extra={"status": "passed", "evidence": "x"}),
        lambda payload: payload.update(gates=[]),
    ],
)
def test_verify_approval_rejects_incomplete_or_mismatched_records(tmp_path: Path, mutate) -> None:
    dist = make_dist(tmp_path)
    manifest = verify_manifest(dist / MANIFEST_FILENAME, dist)
    payload = _approval_payload(manifest)
    mutate(payload)
    approval = tmp_path / "approval.json"
    approval.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ReleaseGateError):
        verify_approval(approval, manifest)


def test_verify_approval_rejects_malformed_json(tmp_path: Path) -> None:
    dist = make_dist(tmp_path)
    manifest = verify_manifest(dist / MANIFEST_FILENAME, dist)
    approval = tmp_path / "approval.json"
    approval.write_text("{broken", encoding="utf-8")
    with pytest.raises(ReleaseGateError):
        verify_approval(approval, manifest)
    approval.write_text("[]", encoding="utf-8")
    with pytest.raises(ReleaseGateError):
        verify_approval(approval, manifest)
