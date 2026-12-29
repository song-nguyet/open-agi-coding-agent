"""Strict, atomic unified-diff parser and workspace patch applier."""

from __future__ import annotations

import os
import re
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from .policy import Policy

_HUNK_HEADER = re.compile(
    r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: .*)?$"
)
Action = Literal["add", "modify", "delete"]


class PatchError(ValueError):
    """Raised when a unified patch is malformed or cannot be applied safely."""


@dataclass(frozen=True)
class Hunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: tuple[str, ...]


@dataclass(frozen=True)
class FilePatch:
    path: str
    action: Action
    hunks: tuple[Hunk, ...]


@dataclass(frozen=True)
class PatchFileStat:
    path: str
    action: Action
    added: int
    removed: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PatchResult:
    files: tuple[PatchFileStat, ...]
    applied: bool
    dry_run: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "files": [stat.to_dict() for stat in self.files],
            "applied": self.applied,
            "dry_run": self.dry_run,
        }


def _normalize_path(raw: str, prefix: str) -> str | None:
    name = raw.split("\t", 1)[0].strip()
    if name == "/dev/null":
        return None
    name = name.removeprefix(prefix)
    if not name or "\\" in name or "\x00" in name or name.startswith("/"):
        raise PatchError("patch path is invalid")
    pure = PurePosixPath(name)
    if any(part in {"", ".", ".."} for part in pure.parts) or str(pure) in {"", "."}:
        raise PatchError("patch path must stay inside the workspace")
    return pure.as_posix()


def parse_unified_patch(patch_text: str) -> tuple[FilePatch, ...]:
    if not patch_text.strip():
        raise PatchError("patch text is empty")
    lines = patch_text.splitlines()
    index = 0
    patches: list[FilePatch] = []
    seen_paths: set[str] = set()
    while index < len(lines):
        line = lines[index]
        if not line.strip() or line.startswith("diff --git "):
            index += 1
            continue
        if not line.startswith("--- "):
            raise PatchError("expected file header '--- '")
        if index + 1 >= len(lines) or not lines[index + 1].startswith("+++ "):
            raise PatchError("expected file header '+++ '")
        old_path = _normalize_path(line[4:], "a/")
        new_path = _normalize_path(lines[index + 1][4:], "b/")
        if old_path is None and new_path is None:
            raise PatchError("patch cannot have both old and new paths as /dev/null")
        if old_path is not None and new_path is not None and old_path != new_path:
            raise PatchError("renames are not supported")
        path = new_path if new_path is not None else old_path
        assert path is not None
        if path in seen_paths:
            raise PatchError(f"duplicate patch entry for {path}")
        seen_paths.add(path)
        if old_path is None:
            action: Action = "add"
        elif new_path is None:
            action = "delete"
        else:
            action = "modify"
        index += 2
        hunks: list[Hunk] = []
        while index < len(lines) and lines[index].startswith("@@ "):
            match = _HUNK_HEADER.match(lines[index])
            if match is None:
                raise PatchError("malformed hunk header")
            old_start = int(match.group(1))
            old_count = int(match.group(2)) if match.group(2) is not None else 1
            new_start = int(match.group(3))
            new_count = int(match.group(4)) if match.group(4) is not None else 1
            index += 1
            hunk_lines: list[str] = []
            old_seen = 0
            new_seen = 0
            while index < len(lines):
                body = lines[index]
                if body.startswith(("@@ ", "--- ")):
                    break
                if body.startswith("diff --git "):
                    break
                if body.startswith("\\"):
                    index += 1
                    continue
                if not body or body[0] not in {" ", "+", "-"}:
                    raise PatchError("invalid hunk line")
                marker = body[0]
                hunk_lines.append(body)
                if marker in {" ", "-"}:
                    old_seen += 1
                if marker in {" ", "+"}:
                    new_seen += 1
                index += 1
            if old_seen != old_count or new_seen != new_count:
                raise PatchError("hunk line counts do not match header")
            hunks.append(Hunk(old_start, old_count, new_start, new_count, tuple(hunk_lines)))
        if not hunks:
            raise PatchError("file patch has no hunks")
        patches.append(FilePatch(path, action, tuple(hunks)))
    if not patches:
        raise PatchError("patch contains no file changes")
    return tuple(patches)


def _apply_hunks(original: str, patch: FilePatch) -> list[str]:
    result = original.splitlines()
    offset = 0
    for hunk in patch.hunks:
        old_lines = [line[1:] for line in hunk.lines if line[0] in {" ", "-"}]
        new_lines = [line[1:] for line in hunk.lines if line[0] in {" ", "+"}]
        base_index = hunk.old_start if hunk.old_count == 0 else hunk.old_start - 1
        target = base_index + offset
        if (
            target < 0
            or target + len(old_lines) > len(result)
            or result[target : target + len(old_lines)] != old_lines
        ):
            raise PatchError(f"hunk context mismatch in {patch.path}")
        result[target : target + len(old_lines)] = new_lines
        offset += len(new_lines) - len(old_lines)
    return result


def _counts(patch: FilePatch) -> tuple[int, int]:
    added = sum(
        1 for hunk in patch.hunks for line in hunk.lines if line.startswith("+")
    )
    removed = sum(
        1 for hunk in patch.hunks for line in hunk.lines if line.startswith("-")
    )
    return added, removed


def apply_unified_patch(
    workspace: Path,
    patch_text: str,
    policy: Policy,
    *,
    dry_run: bool = False,
) -> PatchResult:
    policy.require_write()
    try:
        root = workspace.expanduser().resolve(strict=True)
    except OSError as exc:
        raise PatchError("workspace does not exist") from exc
    if not root.is_dir():
        raise PatchError("workspace must be a directory")
    patches = parse_unified_patch(patch_text)
    prepared: list[tuple[FilePatch, Path, str | None, str | None]] = []
    stats: list[PatchFileStat] = []
    for file_patch in patches:
        try:
            target = policy.workspace_path(root, file_patch.path)
        except PermissionError as exc:
            raise PatchError(str(exc)) from exc
        if target.is_symlink():
            raise PatchError("symlinked targets are not allowed")
        if file_patch.action == "add":
            if target.exists():
                raise PatchError(f"file already exists: {file_patch.path}")
            original = ""
            previous: str | None = None
        else:
            if not target.is_file():
                raise PatchError(f"file does not exist: {file_patch.path}")
            try:
                original = target.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                raise PatchError(f"cannot read text file {file_patch.path}") from exc
            previous = original
        new_lines = _apply_hunks(original, file_patch)
        if file_patch.action == "delete" and new_lines:
            raise PatchError(f"delete patch did not remove all content: {file_patch.path}")
        trailing_newline = original.endswith("\n") if original else True
        if file_patch.action == "delete":
            new_text: str | None = None
        else:
            new_text = "\n".join(new_lines)
            if new_lines and trailing_newline:
                new_text += "\n"
        prepared.append((file_patch, target, new_text, previous))
        added, removed = _counts(file_patch)
        stats.append(PatchFileStat(file_patch.path, file_patch.action, added, removed))
    result = PatchResult(tuple(stats), applied=not dry_run, dry_run=dry_run)
    if dry_run:
        return result
    staged: list[tuple[FilePatch, Path, Path | None, str | None]] = []
    temporary_paths: list[Path] = []
    try:
        for file_patch, target, new_text, previous in prepared:
            if file_patch.action == "delete":
                staged.append((file_patch, target, None, previous))
                continue
            assert new_text is not None
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=target.parent, delete=False
            ) as handle:
                temporary = Path(handle.name)
                handle.write(new_text)
            temporary_paths.append(temporary)
            staged.append((file_patch, target, temporary, previous))
    except OSError as exc:
        for temporary in temporary_paths:
            temporary.unlink(missing_ok=True)
        raise PatchError("failed to prepare patch writes") from exc
    applied: list[tuple[Path, str | None]] = []
    try:
        for file_patch, target, staged_temporary, previous in staged:
            if file_patch.action == "delete":
                target.unlink()
            else:
                assert staged_temporary is not None
                os.replace(staged_temporary, target)
            applied.append((target, previous))
    except OSError as exc:
        for target, previous in reversed(applied):
            try:
                if previous is None:
                    target.unlink(missing_ok=True)
                else:
                    target.write_text(previous, encoding="utf-8")
            except OSError:
                continue
        for remaining in temporary_paths:
            remaining.unlink(missing_ok=True)
        raise PatchError("failed to apply patch atomically") from exc
    return result
