"""Verify release artifacts, checksums, manifest, and optional approval record."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPOSITORY_SRC = str(Path(__file__).resolve().parents[1] / "src")
if _REPOSITORY_SRC not in sys.path:
    sys.path.insert(0, _REPOSITORY_SRC)

from agi_coding_agent.release import (
    MANIFEST_FILENAME,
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
) -> ReleaseManifest:
    if require_approval and approval_path is None:
        raise ReleaseGateError("--approval is required with --require-approval")
    manifest = verify_manifest(
        manifest_path or dist_dir / MANIFEST_FILENAME,
        dist_dir,
        expected_commit=expected_commit,
    )
    if approval_path is not None:
        verify_approval(approval_path, manifest)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=Path("dist"))
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--expected-commit", default=None)
    parser.add_argument("--approval", type=Path, default=None)
    parser.add_argument("--require-approval", action="store_true")
    args = parser.parse_args(argv)
    try:
        manifest = verify_release(
            args.dist,
            manifest_path=args.manifest,
            expected_commit=args.expected_commit,
            approval_path=args.approval,
            require_approval=args.require_approval,
        )
    except ReleaseGateError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"release verification passed: {manifest.version} {manifest.source_commit}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
