"""Deterministic local repository index with bounded snippet retrieval."""

from __future__ import annotations

import fnmatch
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .tracing import redact

_TOKEN = re.compile(r"[A-Za-z0-9_]+")
_IGNORED_DIRS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
SCHEMA_VERSION = 1
MAX_EXCERPT_CHARS = 2_000
MAX_INDEX_BYTES = 16_000_000


class RepositoryIndexError(ValueError):
    """Raised when an index build, query, or manifest is invalid."""


@dataclass(frozen=True)
class IndexedChunk:
    path: str
    start_line: int
    end_line: int
    excerpt: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "excerpt": self.excerpt,
        }


@dataclass(frozen=True)
class SearchSnippet:
    path: str
    start_line: int
    end_line: int
    score: float
    excerpt: str


def _tokens(text: str) -> list[str]:
    return [match.group(0).lower() for match in _TOKEN.finditer(text)]


class RepositoryIndex:
    """Chunk-level lexical index; snippets are redacted and always treated as data."""

    def __init__(self, chunks: tuple[IndexedChunk, ...]) -> None:
        self.chunks = chunks

    @classmethod
    def build(
        cls,
        workspace: Path,
        *,
        max_files: int = 2000,
        max_file_bytes: int = 200_000,
        max_chunks: int = 5000,
        chunk_lines: int = 40,
        overlap_lines: int = 8,
        denied_paths: tuple[str, ...] = (),
    ) -> RepositoryIndex:
        if min(max_files, max_file_bytes, max_chunks, chunk_lines) < 1:
            raise RepositoryIndexError("index limits must be positive")
        if overlap_lines < 0 or overlap_lines >= chunk_lines:
            raise RepositoryIndexError("overlap_lines must be smaller than chunk_lines")
        try:
            root = workspace.expanduser().resolve(strict=True)
        except OSError as exc:
            raise RepositoryIndexError("workspace does not exist") from exc
        if not root.is_dir():
            raise RepositoryIndexError("workspace must be a directory")
        files_seen = 0
        chunks: list[IndexedChunk] = []
        step = chunk_lines - overlap_lines
        for path in sorted(root.rglob("*")):
            relative_parts = path.relative_to(root).parts
            if any(part in _IGNORED_DIRS for part in relative_parts):
                continue
            if any(
                fnmatch.fnmatch(Path(*relative_parts).as_posix(), pattern)
                for pattern in denied_paths
            ):
                continue
            if path.is_symlink() or not path.is_file():
                continue
            files_seen += 1
            if files_seen > max_files:
                raise RepositoryIndexError("workspace exceeds index file limit")
            if path.stat().st_size > max_file_bytes:
                continue
            data = path.read_bytes()
            if b"\x00" in data:
                continue
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            lines = text.splitlines()
            if not lines:
                continue
            relative = Path(*relative_parts).as_posix()
            start = 0
            while start < len(lines):
                end = min(len(lines), start + chunk_lines)
                excerpt = redact("\n".join(lines[start:end]), MAX_EXCERPT_CHARS)
                chunks.append(IndexedChunk(relative, start + 1, end, excerpt))
                if len(chunks) > max_chunks:
                    raise RepositoryIndexError("workspace exceeds index chunk limit")
                if end >= len(lines):
                    break
                start += step
        return cls(tuple(chunks))

    def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        min_score: float = 0.0,
    ) -> tuple[SearchSnippet, ...]:
        if not query.strip():
            raise RepositoryIndexError("query must be non-empty")
        if max_results < 1 or max_results > 50:
            raise RepositoryIndexError("max_results must be between 1 and 50")
        query_terms = sorted(set(_tokens(query)))
        if not query_terms:
            return ()
        doc_tokens = [_tokens(f"{chunk.path}\n{chunk.excerpt}") for chunk in self.chunks]
        total_docs = len(self.chunks)
        idf: dict[str, float] = {}
        for term in query_terms:
            df = sum(1 for tokens in doc_tokens if term in tokens)
            idf[term] = math.log((total_docs + 1) / (df + 1)) + 1.0
        scored: list[SearchSnippet] = []
        for chunk, tokens in zip(self.chunks, doc_tokens, strict=True):
            score = 0.0
            for term in query_terms:
                tf = tokens.count(term)
                if tf:
                    score += idf[term] * tf
            if score <= 0.0 or score < min_score:
                continue
            scored.append(
                SearchSnippet(
                    chunk.path,
                    chunk.start_line,
                    chunk.end_line,
                    round(score, 6),
                    chunk.excerpt,
                )
            )
        scored.sort(key=lambda item: (-item.score, item.path, item.start_line))
        return tuple(scored[:max_results])

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "chunks": [chunk.to_dict() for chunk in self.chunks],
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RepositoryIndex:
        if payload.get("schema_version") != SCHEMA_VERSION:
            raise RepositoryIndexError("unsupported index schema version")
        raw_chunks = payload.get("chunks")
        if not isinstance(raw_chunks, list) or len(raw_chunks) > 10_000:
            raise RepositoryIndexError("index chunks are invalid")
        chunks: list[IndexedChunk] = []
        for item in raw_chunks:
            if not isinstance(item, dict):
                raise RepositoryIndexError("index chunk is invalid")
            path = item.get("path")
            start = item.get("start_line")
            end = item.get("end_line")
            excerpt = item.get("excerpt")
            if (
                not isinstance(path, str)
                or not path
                or path.startswith("/")
                or ".." in Path(path).parts
                or not isinstance(start, int)
                or isinstance(start, bool)
                or not isinstance(end, int)
                or isinstance(end, bool)
                or start < 1
                or end < start
                or not isinstance(excerpt, str)
                or len(excerpt) > MAX_EXCERPT_CHARS
            ):
                raise RepositoryIndexError("index chunk is invalid")
            chunks.append(IndexedChunk(path, start, end, excerpt))
        return cls(tuple(chunks))

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

    @classmethod
    def load(cls, path: Path) -> RepositoryIndex:
        if path.is_symlink() or not path.is_file():
            raise RepositoryIndexError("index file must be a regular file")
        try:
            if path.stat().st_size > MAX_INDEX_BYTES:
                raise RepositoryIndexError("index file exceeds size limit")
            payload = json.loads(path.read_text(encoding="utf-8"))
        except RepositoryIndexError:
            raise
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RepositoryIndexError("index file is invalid") from exc
        if not isinstance(payload, dict):
            raise RepositoryIndexError("index file must be a JSON object")
        return cls.from_dict(payload)
