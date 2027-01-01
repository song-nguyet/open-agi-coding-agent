"""Deterministic Python import graph with internal resolution and cycle detection."""

from __future__ import annotations

import ast
import fnmatch
import json
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

_IGNORED_DIRS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
MAX_IMPORT_GRAPH_BYTES = 16_000_000


class ImportGraphError(ValueError):
    """Raised when import graph construction or persistence fails."""


@dataclass(frozen=True)
class ImportEdge:
    source_path: str
    module: str
    names: tuple[str, ...]
    line: int
    internal: bool
    target_path: str | None
    relative: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "module": self.module,
            "names": list(self.names),
            "line": self.line,
            "internal": self.internal,
            "target_path": self.target_path,
            "relative": self.relative,
        }


def _module_for(path: str) -> str:
    pure = PurePosixPath(path)
    if pure.name == "__init__.py":
        return ".".join(pure.parent.parts)
    return ".".join((*pure.parent.parts, pure.stem))


def _package_for(path: str) -> list[str]:
    pure = PurePosixPath(path)
    if pure.name == "__init__.py":
        return list(pure.parent.parts)
    return list(pure.parent.parts)


@dataclass(frozen=True)
class ImportGraph:
    edges: tuple[ImportEdge, ...]

    @classmethod
    def build(
        cls,
        workspace: Path,
        *,
        max_files: int = 1000,
        max_file_bytes: int = 500_000,
        denied_paths: tuple[str, ...] = (),
    ) -> ImportGraph:
        if max_files < 1 or max_file_bytes < 1:
            raise ImportGraphError("import graph limits must be positive")
        try:
            root = workspace.expanduser().resolve(strict=True)
        except OSError as exc:
            raise ImportGraphError("workspace does not exist") from exc
        if not root.is_dir():
            raise ImportGraphError("workspace must be a directory")
        files: list[str] = []
        for path in sorted(root.rglob("*.py")):
            relative_parts = path.relative_to(root).parts
            relative_path = Path(*relative_parts).as_posix()
            if any(part in _IGNORED_DIRS for part in relative_parts):
                continue
            if any(fnmatch.fnmatch(relative_path, pattern) for pattern in denied_paths):
                continue
            if path.is_symlink() or not path.is_file():
                continue
            files.append(relative_path)
        if len(files) > max_files:
            raise ImportGraphError("workspace exceeds import graph file limit")
        module_to_path: dict[str, str] = {}
        for relative in files:
            module_to_path[_module_for(relative)] = relative
        edges: list[ImportEdge] = []
        for relative in files:
            path = root / relative
            if path.stat().st_size > max_file_bytes:
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        target = module_to_path.get(alias.name)
                        edges.append(
                            ImportEdge(
                                relative,
                                alias.name,
                                (),
                                node.lineno,
                                target is not None,
                                target,
                                False,
                            )
                        )
                elif isinstance(node, ast.ImportFrom):
                    relative_import = node.level > 0
                    names = tuple(alias.name for alias in node.names)
                    if relative_import:
                        base_parts = _package_for(relative)
                        for _ in range(node.level - 1):
                            if base_parts:
                                base_parts.pop()
                        module_parts = base_parts + (
                            node.module.split(".") if node.module else []
                        )
                        module = ".".join(part for part in module_parts if part)
                        target = module_to_path.get(module)
                        if not node.module and names:
                            candidate = (module + "." if module else "") + names[0]
                            if candidate in module_to_path:
                                module = candidate
                                target = module_to_path[candidate]
                    else:
                        module = node.module or ""
                        target = module_to_path.get(module)
                    edges.append(
                        ImportEdge(
                            relative,
                            module,
                            names,
                            node.lineno,
                            target is not None,
                            target,
                            relative_import,
                        )
                    )
        edges.sort(key=lambda item: (item.source_path, item.line, item.module, item.names))
        return cls(tuple(edges))

    def imports_of(self, path: str) -> tuple[ImportEdge, ...]:
        return tuple(edge for edge in self.edges if edge.source_path == path)

    def imported_by(self, path: str) -> tuple[ImportEdge, ...]:
        return tuple(edge for edge in self.edges if edge.target_path == path)

    def cycles(self) -> tuple[tuple[str, ...], ...]:
        graph: dict[str, list[str]] = {}
        for edge in self.edges:
            if edge.internal and edge.target_path is not None:
                graph.setdefault(edge.source_path, []).append(edge.target_path)
        found: set[tuple[str, ...]] = set()
        for start in sorted(graph):
            stack: list[tuple[str, list[str]]] = [(start, [start])]
            while stack:
                node, path = stack.pop()
                for neighbour in sorted(set(graph.get(node, ()))):
                    if neighbour == start:
                        cycle = tuple(path + [start])
                        found.add(cycle)
                    elif neighbour not in path and len(path) <= len(graph):
                        stack.append((neighbour, path + [neighbour]))
        return tuple(sorted(found))

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "edges": [edge.to_dict() for edge in self.edges],
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ImportGraph:
        if payload.get("schema_version") != 1:
            raise ImportGraphError("unsupported import graph schema")
        raw = payload.get("edges")
        if not isinstance(raw, list) or len(raw) > 1_000_000:
            raise ImportGraphError("import graph edges are invalid")
        edges: list[ImportEdge] = []
        for item in raw:
            if not isinstance(item, dict):
                raise ImportGraphError("import edge is invalid")
            source = item.get("source_path")
            module = item.get("module")
            names = item.get("names")
            line = item.get("line")
            internal = item.get("internal")
            target = item.get("target_path")
            relative = item.get("relative", False)
            if (
                not isinstance(source, str)
                or not source
                or source.startswith("/")
                or ".." in Path(source).parts
                or not isinstance(module, str)
                or not isinstance(names, list)
                or not all(isinstance(name, str) for name in names)
                or not isinstance(line, int)
                or isinstance(line, bool)
                or line < 1
                or not isinstance(internal, bool)
                or (target is not None and (
                    not isinstance(target, str)
                    or not target
                    or target.startswith("/")
                    or ".." in Path(target).parts
                ))
                or not isinstance(relative, bool)
            ):
                raise ImportGraphError("import edge is invalid")
            edges.append(ImportEdge(source, module, tuple(names), line, internal, target, relative))
        return cls(tuple(edges))

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

    @classmethod
    def load(cls, path: Path) -> ImportGraph:
        if path.is_symlink() or not path.is_file():
            raise ImportGraphError("import graph file must be a regular file")
        try:
            if path.stat().st_size > MAX_IMPORT_GRAPH_BYTES:
                raise ImportGraphError("import graph file exceeds size limit")
            payload = json.loads(path.read_text(encoding="utf-8"))
        except ImportGraphError:
            raise
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ImportGraphError("import graph file is invalid") from exc
        if not isinstance(payload, dict):
            raise ImportGraphError("import graph must be a JSON object")
        return cls.from_dict(payload)
