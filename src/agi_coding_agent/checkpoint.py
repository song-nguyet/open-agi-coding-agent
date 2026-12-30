"""Bounded workspace checkpoints with deterministic manifests and restore."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from .tracing import redact

IGNORED_DIRS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
CACHE_DIRS = IGNORED_DIRS - {".git"}
_ID_PATTERN = set("0123456789abcdef")


class CheckpointError(ValueError):
    """Raised when a checkpoint request or manifest is invalid."""


@dataclass(frozen=True)
class Checkpoint:
    checkpoint_id: str
    manifest_path: Path
    file_count: int
    total_bytes: int


@dataclass(frozen=True)
class _Entry:
    path: str
    sha256: str
    size: int


class WorkspaceCheckpoint:
    """Snapshot workspace files outside the workspace for retry/rollback."""

    def __init__(
        self,
        workspace: Path,
        store_dir: Path,
        *,
        max_files: int = 5000,
        max_total_bytes: int = 100_000_000,
    ) -> None:
        resolved = workspace.expanduser().resolve(strict=True)
        if not resolved.is_dir():
            raise CheckpointError("workspace must be a directory")
        store = store_dir.expanduser().resolve(strict=False)
        if store == resolved or resolved in store.parents:
            raise CheckpointError("checkpoint store must be outside the workspace")
        if max_files < 1 or max_total_bytes < 1:
            raise CheckpointError("checkpoint limits must be positive")
        self.workspace = resolved
        self.store_dir = store
        self.max_files = max_files
        self.max_total_bytes = max_total_bytes

    def _iter_current(self) -> list[tuple[str, Path]]:
        files: list[tuple[str, Path]] = []
        for path in sorted(self.workspace.rglob("*")):
            if any(part in IGNORED_DIRS for part in path.relative_to(self.workspace).parts):
                continue
            if path.is_symlink():
                raise CheckpointError("symlinks are not allowed in checkpoints")
            if path.is_file():
                files.append((path.relative_to(self.workspace).as_posix(), path))
        return files

    def create(self) -> Checkpoint:
        files = self._iter_current()
        if len(files) > self.max_files:
            raise CheckpointError("workspace exceeds checkpoint file limit")
        entries: list[_Entry] = []
        total = 0
        for relative, path in files:
            data = path.read_bytes()
            total += len(data)
            if total > self.max_total_bytes:
                raise CheckpointError("workspace exceeds checkpoint size limit")
            entries.append(_Entry(relative, hashlib.sha256(data).hexdigest(), len(data)))
        payload = {
            "schema_version": 1,
            "entries": [
                {"path": entry.path, "sha256": entry.sha256, "size": entry.size}
                for entry in entries
            ],
        }
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]
        directory = self.store_dir / digest
        manifest_path = directory / "manifest.json"
        if not manifest_path.exists():
            files_dir = directory / "files"
            files_dir.mkdir(parents=True, exist_ok=True)
            for relative, source in files:
                target = files_dir / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
            manifest_path.write_text(
                json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
        return Checkpoint(digest, manifest_path, len(entries), total)

    def _load(self, checkpoint_id: str) -> dict[str, _Entry]:
        if not checkpoint_id or any(char not in _ID_PATTERN for char in checkpoint_id):
            raise CheckpointError("invalid checkpoint id")
        manifest_path = self.store_dir / checkpoint_id / "manifest.json"
        if not manifest_path.is_file():
            raise CheckpointError("checkpoint does not exist")
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CheckpointError("checkpoint manifest is invalid") from exc
        if not isinstance(payload, dict) or payload.get("schema_version") != 1:
            raise CheckpointError("checkpoint manifest is invalid")
        raw_entries = payload.get("entries")
        if not isinstance(raw_entries, list):
            raise CheckpointError("checkpoint manifest is invalid")
        entries: dict[str, _Entry] = {}
        for item in raw_entries:
            if not isinstance(item, dict):
                raise CheckpointError("checkpoint manifest is invalid")
            path, sha, size = item.get("path"), item.get("sha256"), item.get("size")
            if (
                not isinstance(path, str)
                or not path
                or path.startswith("/")
                or ".." in Path(path).parts
                or not isinstance(sha, str)
                or len(sha) != 64
                or not isinstance(size, int)
                or isinstance(size, bool)
                or size < 0
            ):
                raise CheckpointError("checkpoint manifest is invalid")
            entries[path] = _Entry(path, sha, size)
        return entries

    def list(self) -> tuple[Checkpoint, ...]:
        """List valid checkpoint manifests in deterministic id order."""
        if not self.store_dir.exists():
            return ()
        if not self.store_dir.is_dir() or self.store_dir.is_symlink():
            raise CheckpointError("checkpoint store must be a regular directory")
        checkpoints: list[Checkpoint] = []
        for directory in sorted(self.store_dir.iterdir(), key=lambda item: item.name):
            if not directory.is_dir() or directory.is_symlink():
                continue
            manifest = directory / "manifest.json"
            if not manifest.is_file():
                continue
            entries = self._load(directory.name)
            checkpoints.append(
                Checkpoint(
                    directory.name,
                    manifest,
                    len(entries),
                    sum(entry.size for entry in entries.values()),
                )
            )
        return tuple(checkpoints)

    def diff(self, checkpoint_id: str) -> tuple[tuple[str, str], ...]:
        saved = self._load(checkpoint_id)
        current_entries = {relative: path for relative, path in self._iter_current()}
        modified: list[str] = []
        removed: list[str] = []
        added: list[str] = []
        for path in sorted(set(saved) | set(current_entries)):
            if path in saved and path in current_entries:
                sha = hashlib.sha256(current_entries[path].read_bytes()).hexdigest()
                if sha != saved[path].sha256:
                    modified.append(path)
            elif path in saved:
                removed.append(path)
            else:
                added.append(path)
        return tuple(
            [("modified", path) for path in modified]
            + [("removed", path) for path in removed]
            + [("added", path) for path in added]
        )

    def patch(self, checkpoint_id: str, *, max_chars: int = 20_000) -> str:
        if max_chars < 1:
            raise CheckpointError("max_chars must be positive")
        saved = self._load(checkpoint_id)
        files_dir = self.store_dir / checkpoint_id / "files"
        current = {relative: path for relative, path in self._iter_current()}
        pieces: list[str] = []
        for relative in sorted(set(saved) | set(current)):
            old_bytes = (files_dir / relative).read_bytes() if relative in saved else b""
            new_bytes = current[relative].read_bytes() if relative in current else b""
            if old_bytes == new_bytes:
                continue
            old_text = old_bytes.decode("utf-8", errors="replace")
            new_text = new_bytes.decode("utf-8", errors="replace")
            diff = difflib.unified_diff(
                old_text.splitlines(keepends=True),
                new_text.splitlines(keepends=True),
                fromfile=f"a/{relative}" if relative in saved else "/dev/null",
                tofile=f"b/{relative}" if relative in current else "/dev/null",
            )
            piece = redact("".join(diff), max_chars)
            if piece:
                pieces.append(piece if piece.endswith("\n") else piece + "\n")
        text = "".join(pieces)
        if len(text) <= max_chars:
            return text
        marker = "\n... diff truncated ...\n"
        keep = max(0, max_chars - len(marker))
        return text[:keep] + marker[: max_chars - keep]

    def restore(self, checkpoint_id: str) -> None:
        saved = self._load(checkpoint_id)
        files_dir = self.store_dir / checkpoint_id / "files"
        for cache in sorted(self.workspace.rglob("*")):
            if cache.is_dir() and cache.name in CACHE_DIRS and not cache.is_symlink():
                shutil.rmtree(cache)
        for relative, path in self._iter_current():
            if relative not in saved:
                path.unlink()
        for relative, entry in saved.items():
            source = files_dir / relative
            if not source.is_file():
                raise CheckpointError("checkpoint data is missing")
            data = source.read_bytes()
            if hashlib.sha256(data).hexdigest() != entry.sha256:
                raise CheckpointError("checkpoint data is corrupted")
            target = self.workspace / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_symlink():
                raise CheckpointError("symlinks are not allowed in checkpoints")
            temporary = target.with_name(f".{target.name}.restore.tmp")
            temporary.write_bytes(data)
            os.replace(temporary, target)
