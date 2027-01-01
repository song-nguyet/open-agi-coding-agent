"""Bounded repository inspection and atomic patch primitives."""

from __future__ import annotations

import fnmatch
import hashlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .policy import Policy


@dataclass(frozen=True)
class FileContent:
    path: str
    content: str
    sha256: str


@dataclass(frozen=True)
class SearchHit:
    path: str
    line: int
    text: str


class RepositoryReader:
    def __init__(self, workspace: Path, policy: Policy | None = None) -> None:
        try:
            resolved = workspace.expanduser().resolve(strict=True)
        except OSError as exc:
            raise ValueError("workspace does not exist") from exc
        if not resolved.is_dir():
            raise ValueError("workspace must be a directory")
        self.workspace = resolved
        self.policy = policy or Policy()

    def read(self, relative_path: str, max_bytes: int | None = None) -> FileContent:
        path = self.policy.workspace_path(self.workspace, relative_path)
        if not path.is_file():
            raise ValueError("path is not a regular file")
        limit = max_bytes or self.policy.max_file_bytes
        if path.stat().st_size > limit:
            raise ValueError("file exceeds read limit")
        content = path.read_text(encoding="utf-8")
        return FileContent(relative_path, content, hashlib.sha256(content.encode()).hexdigest())

    def list_files(
        self, limit: int = 200, *, pattern: str | None = None
    ) -> tuple[str, ...]:
        if limit < 1 or limit > 500:
            raise ValueError("limit must be between 1 and 500")
        if pattern is not None and (not isinstance(pattern, str) or "\x00" in pattern):
            raise ValueError("pattern must be a valid glob string")
        files: list[str] = []
        for path in sorted(self.workspace.rglob("*")):
            if len(files) >= limit:
                break
            if not path.is_file() or path.is_symlink():
                continue
            relative = path.relative_to(self.workspace)
            if ".git" in relative.parts:
                continue
            relative_text = str(relative)
            if any(
                fnmatch.fnmatch(relative_text, denied)
                for denied in self.policy.denied_paths
            ):
                continue
            if pattern is not None and not fnmatch.fnmatch(relative_text, pattern):
                continue
            files.append(relative_text)
        return tuple(files)

    def search(
        self,
        needle: str,
        max_hits: int = 100,
        max_bytes: int = 1_000_000,
        path_prefix: str | None = None,
    ) -> tuple[SearchHit, ...]:
        if not needle or max_hits < 1 or max_bytes < 1:
            raise ValueError("needle and search limits must be positive")
        if path_prefix is not None and (
            not isinstance(path_prefix, str) or "\x00" in path_prefix
        ):
            raise ValueError("path_prefix must be a valid string")
        hits: list[SearchHit] = []
        consumed = 0
        for path in sorted(self.workspace.rglob("*")):
            if len(hits) >= max_hits or not path.is_file() or path.is_symlink():
                continue
            relative = str(path.relative_to(self.workspace))
            if ".git" in Path(relative).parts:
                continue
            if any(
                fnmatch.fnmatch(relative, denied)
                for denied in self.policy.denied_paths
            ):
                continue
            if path_prefix is not None and not relative.startswith(path_prefix):
                continue
            remaining = max_bytes - consumed
            if remaining <= 0:
                break
            try:
                with path.open("rb") as handle:
                    data = handle.read(remaining + 1)
            except OSError:
                continue
            if len(data) > remaining:
                continue
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            consumed += len(data)
            for line_number, line in enumerate(text.splitlines(), 1):
                if needle in line:
                    hits.append(SearchHit(relative, line_number, line[:1000]))
                    if len(hits) >= max_hits:
                        break
        return tuple(hits)


class PatchTool:
    def __init__(self, workspace: Path, policy: Policy | None = None) -> None:
        self.reader = RepositoryReader(workspace, policy)

    def replace(self, relative_path: str, content: str, expected_sha256: str) -> FileContent:
        self.reader.policy.require_write()
        current = self.reader.read(relative_path)
        if current.sha256 != expected_sha256:
            raise ValueError("file changed since expected revision")
        if len(content.encode("utf-8")) > self.reader.policy.max_file_bytes:
            raise ValueError("content exceeds write limit")
        target = self.reader.policy.workspace_path(self.reader.workspace, relative_path)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=target.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content)
        os.replace(temporary, target)
        return self.reader.read(relative_path)
