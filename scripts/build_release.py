"""Build deterministic release artifacts twice and verify reproducibility."""

from __future__ import annotations

import argparse
import gzip
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Callable
from pathlib import Path

_REPOSITORY_SRC = str(Path(__file__).resolve().parents[1] / "src")
if _REPOSITORY_SRC not in sys.path:
    sys.path.insert(0, _REPOSITORY_SRC)

from agi_coding_agent import __version__
from agi_coding_agent.release import (
    CHECKSUMS_FILENAME,
    MANIFEST_FILENAME,
    PACKAGE_NAME,
    ReleaseGateError,
    ReleaseManifest,
    collect_artifacts,
    compare_builds,
    validate_git_commit,
    write_checksums,
    write_manifest,
)

BuildCallable = Callable[[Path, Path, dict[str, str]], None]


def deterministic_build_env(source_date_epoch: int) -> dict[str, str]:
    if isinstance(source_date_epoch, bool) or not isinstance(source_date_epoch, int) or source_date_epoch < 0:
        raise ReleaseGateError("source_date_epoch must be a non-negative integer")
    return {
        "SOURCE_DATE_EPOCH": str(source_date_epoch),
        "TZ": "UTC",
        "LC_ALL": "C",
        "PYTHONHASHSEED": "0",
    }


def _git_output(repo_root: Path, args: list[str]) -> str:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=repo_root,
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ReleaseGateError("git command failed while preparing the release") from exc
    return completed.stdout.strip()


def resolve_commit(repo_root: Path, override: str | None = None) -> str:
    if override is not None:
        return validate_git_commit(override)
    return validate_git_commit(_git_output(repo_root, ["rev-parse", "HEAD"]))


def resolve_source_date_epoch(repo_root: Path, override: int | None = None) -> int:
    if override is not None:
        if isinstance(override, bool) or not isinstance(override, int) or override < 0:
            raise ReleaseGateError("source_date_epoch must be a non-negative integer")
        return override
    raw = _git_output(repo_root, ["log", "-1", "--format=%ct"])
    try:
        value = int(raw)
    except ValueError as exc:
        raise ReleaseGateError("git commit timestamp is not an integer") from exc
    if value < 0:
        raise ReleaseGateError("source_date_epoch must be a non-negative integer")
    return value


def ensure_clean_worktree(repo_root: Path) -> None:
    status = _git_output(repo_root, ["status", "--porcelain"])
    if status:
        raise ReleaseGateError("git worktree must be clean before building a release")


def normalize_sdist(path: Path, source_date_epoch: int) -> None:
    if isinstance(source_date_epoch, bool) or not isinstance(source_date_epoch, int) or source_date_epoch < 0:
        raise ReleaseGateError("source_date_epoch must be a non-negative integer")
    if path.is_symlink() or not path.is_file():
        raise ReleaseGateError("sdist must be a regular file")
    temporary = path.with_name(f".{path.name}.tmp")
    try:
        with (
            tarfile.open(path, "r:gz") as source,
            temporary.open("wb") as raw,
            gzip.GzipFile(
                filename="",
                mode="wb",
                compresslevel=9,
                fileobj=raw,
                mtime=source_date_epoch,
            ) as compressed,
            tarfile.open(fileobj=compressed, mode="w") as target,
        ):
            for member in source.getmembers():
                normalized = tarfile.TarInfo(member.name)
                normalized.type = member.type
                normalized.mode = member.mode
                normalized.mtime = source_date_epoch
                normalized.uid = 0
                normalized.gid = 0
                normalized.uname = ""
                normalized.gname = ""
                normalized.linkname = member.linkname
                if member.isfile():
                    handle = source.extractfile(member)
                    if handle is None:
                        raise ReleaseGateError("sdist member cannot be read")
                    data = handle.read()
                    normalized.size = len(data)
                    target.addfile(normalized, io.BytesIO(data))
                else:
                    target.addfile(normalized)
        os.replace(temporary, path)
    except (OSError, tarfile.TarError, ValueError) as exc:
        temporary.unlink(missing_ok=True)
        if isinstance(exc, ReleaseGateError):
            raise
        raise ReleaseGateError("cannot normalize sdist archive") from exc


def build_command(repo_root: Path, outdir: Path, env: dict[str, str]) -> None:
    try:
        subprocess.run(
            [sys.executable, "-m", "build", "--no-isolation", "--outdir", str(outdir)],
            cwd=repo_root,
            env={**os.environ, **env},
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ReleaseGateError("release build command failed") from exc
    try:
        epoch = int(env["SOURCE_DATE_EPOCH"])
    except (KeyError, ValueError) as exc:
        raise ReleaseGateError("source_date_epoch is missing from the build environment") from exc
    for sdist in sorted(outdir.glob("*.tar.gz")):
        normalize_sdist(sdist, epoch)


def build_reproducibly(
    repo_root: Path,
    output_dir: Path,
    *,
    source_commit: str,
    source_date_epoch: int,
    version: str,
    builder: BuildCallable = build_command,
    check_clean: bool = True,
) -> ReleaseManifest:
    validate_git_commit(source_commit)
    env = deterministic_build_env(source_date_epoch)
    if check_clean:
        ensure_clean_worktree(repo_root)
    if output_dir.is_symlink() or (output_dir.exists() and (not output_dir.is_dir() or any(output_dir.iterdir()))):
        raise ReleaseGateError("output directory must be empty or absent")

    with tempfile.TemporaryDirectory(prefix="agi-release-") as temporary:
        root = Path(temporary)
        first = root / "first"
        second = root / "second"
        first.mkdir()
        second.mkdir()
        builder(repo_root, first, dict(env))
        builder(repo_root, second, dict(env))
        artifacts = compare_builds(first, second)
        manifest = ReleaseManifest.from_dict(
            ReleaseManifest(
                schema_version=1,
                package=PACKAGE_NAME,
                version=version,
                source_commit=source_commit,
                source_date_epoch=source_date_epoch,
                reproducible=True,
                artifacts=artifacts,
            ).to_dict()
        )
        output_dir.mkdir(parents=True, exist_ok=True)
        for artifact in artifacts:
            shutil.copyfile(first / artifact.name, output_dir / artifact.name)
        copied = collect_artifacts(output_dir)
        if copied != manifest.artifacts:
            raise ReleaseGateError("copied release artifacts differ from the reproducible build")
        write_checksums(manifest.artifacts, output_dir / CHECKSUMS_FILENAME)
        write_manifest(manifest, output_dir / MANIFEST_FILENAME)
        return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path("."))
    parser.add_argument("--output-dir", type=Path, default=Path("dist"))
    parser.add_argument("--commit", default=None)
    parser.add_argument("--source-date-epoch", type=int, default=None)
    parser.add_argument("--version", default=__version__)
    args = parser.parse_args(argv)
    try:
        repo_root = args.repo.expanduser().resolve()
        if not repo_root.is_dir():
            raise ReleaseGateError("repository root must be an existing directory")
        source_date_epoch = resolve_source_date_epoch(repo_root, args.source_date_epoch)
        source_commit = resolve_commit(repo_root, args.commit)
        manifest = build_reproducibly(
            repo_root,
            args.output_dir,
            source_commit=source_commit,
            source_date_epoch=source_date_epoch,
            version=args.version,
        )
    except ReleaseGateError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"built {len(manifest.artifacts)} artifacts for {manifest.version} at {manifest.source_commit}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
