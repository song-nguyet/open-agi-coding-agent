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


def _fake_builder(version: str = VERSION):
    def build(repo_root: Path, outdir: Path, env: dict[str, str]) -> None:
        del repo_root
        payload = f"epoch={env['SOURCE_DATE_EPOCH']}".encode()
        (outdir / f"open_agi_coding_agent-{version}-py3-none-any.whl").write_bytes(b"wheel:" + payload)
        (outdir / f"open_agi_coding_agent-{version}.tar.gz").write_bytes(b"sdist:" + payload)

    return build


def test_deterministic_build_env_and_resolvers(tmp_path: Path) -> None:
    from scripts.build_release import (
        deterministic_build_env,
        resolve_commit,
        resolve_source_date_epoch,
    )

    assert deterministic_build_env(123) == {
        "SOURCE_DATE_EPOCH": "123",
        "TZ": "UTC",
        "LC_ALL": "C",
        "PYTHONHASHSEED": "0",
    }
    assert resolve_commit(tmp_path, COMMIT) == COMMIT
    assert resolve_source_date_epoch(tmp_path, 42) == 42
    with pytest.raises(ReleaseGateError):
        resolve_commit(tmp_path, "bad")
    with pytest.raises(ReleaseGateError):
        resolve_source_date_epoch(tmp_path, -1)


def test_build_reproducibly_writes_artifacts_and_manifest(tmp_path: Path) -> None:
    from scripts.build_release import build_reproducibly

    output = tmp_path / "out"
    manifest = build_reproducibly(
        tmp_path,
        output,
        source_commit=COMMIT,
        source_date_epoch=1_700_000_000,
        version=VERSION,
        builder=_fake_builder(),
        check_clean=False,
    )
    assert manifest.source_commit == COMMIT
    assert manifest.source_date_epoch == 1_700_000_000
    assert len(manifest.artifacts) == 2
    assert (output / MANIFEST_FILENAME).is_file()
    assert (output / CHECKSUMS_FILENAME).is_file()
    verified = verify_manifest(output / MANIFEST_FILENAME, output, expected_commit=COMMIT)
    assert verified == manifest


def test_build_reproducibly_rejects_nonreproducible_or_nonempty_output(tmp_path: Path) -> None:
    from scripts.build_release import build_reproducibly

    calls = 0

    def flaky(repo_root: Path, outdir: Path, env: dict[str, str]) -> None:
        nonlocal calls
        calls += 1
        payload = b"wheel" if calls == 1 else b"different"
        (outdir / f"open_agi_coding_agent-{VERSION}-py3-none-any.whl").write_bytes(payload)
        (outdir / f"open_agi_coding_agent-{VERSION}.tar.gz").write_bytes(b"sdist")
        del repo_root, env

    output = tmp_path / "out"
    with pytest.raises(ReleaseGateError):
        build_reproducibly(
            tmp_path,
            output,
            source_commit=COMMIT,
            source_date_epoch=0,
            version=VERSION,
            builder=flaky,
            check_clean=False,
        )
    assert not output.exists() or list(output.iterdir()) == []

    output.mkdir(exist_ok=True)
    (output / "keep.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(ReleaseGateError):
        build_reproducibly(
            tmp_path,
            output,
            source_commit=COMMIT,
            source_date_epoch=0,
            version=VERSION,
            builder=_fake_builder(),
            check_clean=False,
        )
    assert (output / "keep.txt").read_text(encoding="utf-8") == "keep"


def _git_repo(path: Path) -> None:
    import subprocess

    path.mkdir()
    for args in (
        ["git", "init", "-q"],
        ["git", "config", "user.email", "test@example.com"],
        ["git", "config", "user.name", "Test"],
    ):
        subprocess.run(args, cwd=path, check=True)
    (path / "tracked.txt").write_text("one", encoding="utf-8")
    subprocess.run(["git", "add", "tracked.txt"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-qm", "initial"], cwd=path, check=True)


def test_build_reproducibly_requires_clean_git_worktree(tmp_path: Path) -> None:
    from scripts.build_release import build_reproducibly, ensure_clean_worktree

    repo = tmp_path / "repo"
    _git_repo(repo)
    ensure_clean_worktree(repo)
    output = tmp_path / "clean-out"
    build_reproducibly(
        repo,
        output,
        source_commit=COMMIT,
        source_date_epoch=0,
        version=VERSION,
        builder=_fake_builder(),
        check_clean=True,
    )
    (repo / "tracked.txt").write_text("changed", encoding="utf-8")
    with pytest.raises(ReleaseGateError):
        ensure_clean_worktree(repo)
    with pytest.raises(ReleaseGateError):
        build_reproducibly(
            repo,
            tmp_path / "dirty-out",
            source_commit=COMMIT,
            source_date_epoch=0,
            version=VERSION,
            builder=_fake_builder(),
            check_clean=True,
        )


def test_build_release_cli_rejects_invalid_inputs(tmp_path: Path, capsys) -> None:
    from scripts.build_release import main

    assert main([
        "--repo", str(tmp_path), "--output-dir", str(tmp_path / "out"),
        "--commit", COMMIT, "--source-date-epoch", "-1",
    ]) == 2
    assert "error:" in capsys.readouterr().err
    assert main([
        "--repo", str(tmp_path), "--output-dir", str(tmp_path / "out"),
        "--commit", "bad", "--source-date-epoch", "0",
    ]) == 2
    assert "error:" in capsys.readouterr().err
    repo = tmp_path / "repo"
    _git_repo(repo)
    (repo / "tracked.txt").write_text("dirty", encoding="utf-8")
    assert main([
        "--repo", str(repo), "--output-dir", str(tmp_path / "out"),
        "--commit", COMMIT, "--source-date-epoch", "0",
    ]) == 2
    assert "error:" in capsys.readouterr().err


def test_verify_release_cli_success_and_failures(tmp_path: Path, capsys) -> None:
    from scripts.verify_release import main, verify_release

    dist = make_dist(tmp_path)
    manifest = verify_manifest(dist / MANIFEST_FILENAME, dist)
    assert main(["--dist", str(dist), "--expected-commit", COMMIT]) == 0
    output = capsys.readouterr().out
    assert f"release verification passed: {VERSION} {COMMIT}" in output
    assert verify_release(dist, expected_commit=COMMIT) == manifest

    assert main(["--dist", str(dist), "--expected-commit", "b" * 40]) == 2
    assert "error:" in capsys.readouterr().err
    assert main(["--dist", str(dist), "--require-approval"]) == 2
    assert "error:" in capsys.readouterr().err

    pending = tmp_path / "pending.json"
    pending.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    assert main(["--dist", str(dist), "--approval", str(pending)]) == 2
    assert "error:" in capsys.readouterr().err
    assert main(["--dist", str(dist), "--require-approval", "--approval", str(pending)]) == 2
    assert "error:" in capsys.readouterr().err

    approval = tmp_path / "approval.json"
    approval.write_text(json.dumps(_approval_payload(manifest)), encoding="utf-8")
    assert main([
        "--dist", str(dist),
        "--expected-commit", COMMIT,
        "--require-approval",
        "--approval", str(approval),
    ]) == 0
    assert "release verification passed:" in capsys.readouterr().out

    wheel = dist / f"open_agi_coding_agent-{VERSION}-py3-none-any.whl"
    wheel.write_bytes(b"tampered")
    assert main(["--dist", str(dist)]) == 2
    assert "error:" in capsys.readouterr().err


def test_verify_release_requires_approval_and_complete_bundle_set(tmp_path: Path) -> None:
    from scripts.verify_release import verify_release

    dist = make_dist(tmp_path)
    manifest = verify_release(dist)
    approvals = tmp_path / "approvals"
    approvals.mkdir()
    options = {"require_approval": True, "approval_dir": approvals}
    with pytest.raises(ReleaseGateError, match="approval record must be a regular file"):
        verify_release(dist, **options)
    (approvals / f"{VERSION}.json").write_text(json.dumps(_approval_payload(manifest)))
    names = [CHECKSUMS_FILENAME, *(item.name for item in manifest.artifacts)]
    for name in names:
        (dist / f"{name}.sigstore.json").write_text("test bundle placeholder")
    bundle = dist / f"{MANIFEST_FILENAME}.sigstore.json"
    with pytest.raises(ReleaseGateError, match="missing or empty Sigstore bundle"):
        verify_release(dist, require_bundles=True, **options)
    bundle.touch()
    with pytest.raises(ReleaseGateError, match="missing or empty Sigstore bundle"):
        verify_release(dist, require_bundles=True, **options)
    bundle.write_text("test bundle placeholder")
    assert verify_release(dist, require_bundles=True, **options) == manifest


def _write_sdist(path: Path, mtime: int, content: bytes) -> None:
    import gzip
    import io
    import tarfile

    with (
        path.open("wb") as raw,
        gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=mtime) as gz,
        tarfile.open(fileobj=gz, mode="w") as tar,
    ):
        info = tarfile.TarInfo("pkg-0.1.0/README.md")
        info.size = len(content)
        info.mtime = mtime
        tar.addfile(info, io.BytesIO(content))


def test_normalize_sdist_makes_archive_reproducible(tmp_path: Path) -> None:
    from scripts.build_release import normalize_sdist

    left = tmp_path / "left.tar.gz"
    right = tmp_path / "right.tar.gz"
    _write_sdist(left, 100, b"same-content")
    _write_sdist(right, 999, b"same-content")
    normalize_sdist(left, 123)
    normalize_sdist(right, 123)
    assert left.read_bytes() == right.read_bytes()
    import tarfile

    with tarfile.open(left, "r:gz") as tar:
        member = tar.getmember("pkg-0.1.0/README.md")
        assert member.mtime == 123
        assert member.uid == 0 and member.gid == 0
        assert member.uname == "" and member.gname == ""
        assert tar.extractfile(member).read() == b"same-content"


def test_release_scripts_import_their_repository_package(tmp_path: Path) -> None:
    import os
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[1]
    dist = make_dist(tmp_path)
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    verified = subprocess.run(
        [
            sys.executable,
            "scripts/verify_release.py",
            "--dist",
            str(dist),
            "--expected-commit",
            COMMIT,
        ],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert verified.returncode == 0, verified.stderr
    assert "release verification passed:" in verified.stdout

    rejected = subprocess.run(
        [
            sys.executable,
            "scripts/build_release.py",
            "--repo",
            str(tmp_path),
            "--output-dir",
            str(tmp_path / "out"),
            "--commit",
            "bad",
            "--source-date-epoch",
            "0",
        ],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert rejected.returncode == 2
    assert "error:" in rejected.stderr


def test_release_docs_and_approval_template_match_required_gates() -> None:
    root = Path(__file__).resolve().parents[1]
    template = json.loads((root / "docs/release/approval-template.json").read_text(encoding="utf-8"))
    assert template["schema_version"] == 1
    assert template["package"] == PACKAGE_NAME
    assert template["version"] == VERSION
    assert set(template["gates"]) == set(REQUIRED_GATES)
    assert all(entry["status"] == "pending" for entry in template["gates"].values())
    assert template["rollback_plan"] == "docs/release/migration-and-rollback.md"
    assert template["migration_notes"] == "docs/release/migration-and-rollback.md"

    process = (root / "docs/release/process.md").read_text(encoding="utf-8").lower()
    assert "source_commit" in process
    assert "sha256sum" in process
    assert "sigstore" in process
    migration = (root / "docs/release/migration-and-rollback.md").read_text(encoding="utf-8").lower()
    assert "yank" in migration
    assert "rollback" in migration
