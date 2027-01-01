"""Verify release artifacts, checksums, manifest, and optional approval record."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPOSITORY_SRC = str(Path(__file__).resolve().parents[1] / "src")
if _REPOSITORY_SRC not in sys.path:
    sys.path.insert(0, _REPOSITORY_SRC)

from agi_coding_agent.release import (
    CHECKSUMS_FILENAME,
    MANIFEST_FILENAME,
    SIGSTORE_SUFFIX,
    ReleaseGateError,
    ReleaseManifest,
    verify_approval,
    verify_manifest,
)


def verify_release(
    dist_dir: Path,
    manifest_path: Path | None = None,
    expected_commit: str | None = None,
    approval_path: Path | None = None,
    require_approval: bool = False,
    approval_dir: Path | None = None,
    require_bundles: bool = False,
) -> ReleaseManifest:
    if approval_path is not None and approval_dir is not None:
        raise ReleaseGateError("choose either --approval or --approval-dir")
    if require_approval and approval_path is None and approval_dir is None:
        raise ReleaseGateError("--approval or --approval-dir is required with --require-approval")
    manifest_file = manifest_path or dist_dir / MANIFEST_FILENAME
    manifest = verify_manifest(manifest_file, dist_dir, expected_commit=expected_commit)
    if require_bundles:
        for name in (manifest_file.name, CHECKSUMS_FILENAME, *(item.name for item in manifest.artifacts)):
            bundle = dist_dir / (name + SIGSTORE_SUFFIX)
            if bundle.is_symlink() or not bundle.is_file() or bundle.stat().st_size == 0:
                raise ReleaseGateError(f"missing or empty Sigstore bundle: {name}")
    if approval_dir is not None:
        approval_path = approval_dir / f"{manifest.version}.json"
    if approval_path is not None:
        verify_approval(approval_path, manifest)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=Path("dist"))
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--expected-commit", default=None)
    approval = parser.add_mutually_exclusive_group()
    approval.add_argument("--approval", type=Path, default=None)
    approval.add_argument("--approval-dir", type=Path, default=None)
    parser.add_argument("--require-approval", action="store_true")
    parser.add_argument("--require-bundles", action="store_true", help="Require nonempty Sigstore companion files (does not verify signatures)")
    args = parser.parse_args(argv)
    try:
        manifest = verify_release(
            args.dist,
            manifest_path=args.manifest,
            expected_commit=args.expected_commit,
            approval_path=args.approval,
            require_approval=args.require_approval,
            approval_dir=args.approval_dir,
            require_bundles=args.require_bundles,
        )
    except ReleaseGateError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"release verification passed: {manifest.version} {manifest.source_commit}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
