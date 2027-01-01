"""Deterministic Python AST symbol index with bounded lookup and persistence."""

from __future__ import annotations

import ast
import fnmatch
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from .tracing import redact

Kind = Literal["class", "function", "method"]
VALID_KINDS = {"class", "function", "method"}
MAX_SYMBOL_INDEX_BYTES = 24_000_000
_IGNORED_DIRS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}


class SymbolIndexError(ValueError):
    """Raised when symbol indexing, querying, or loading fails."""


@dataclass(frozen=True)
class Symbol:
    name: str
    qualified_name: str
    kind: Kind
    path: str
    line: int
    end_line: int
    signature: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Reference:
    path: str
    line: int
    kind: Literal["name", "attribute"]
    context: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class _Collector(ast.NodeVisitor):
    def __init__(self, path: str) -> None:
        self.path = path
        self.stack: list[tuple[str, Kind]] = []
        self.symbols: list[Symbol] = []

    def _qualified(self, name: str) -> str:
        return ".".join([*(item[0] for item in self.stack), name])

    def _add(
        self,
        node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef,
        kind: Kind,
        signature: str,
    ) -> None:
        name = node.name
        self.symbols.append(
            Symbol(
                name=name,
                qualified_name=self._qualified(name),
                kind=kind,
                path=self.path,
                line=node.lineno,
                end_line=node.end_lineno or node.lineno,
                signature=redact(signature, 1000),
            )
        )

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        bases = ", ".join(ast.unparse(base) for base in node.bases)
        signature = f"class {node.name}({bases})" if bases else f"class {node.name}"
        self._add(node, "class", signature)
        self.stack.append((node.name, "class"))
        self.generic_visit(node)
        self.stack.pop()

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, prefix: str) -> None:
        kind: Kind = "method" if self.stack and self.stack[-1][1] == "class" else "function"
        args = ast.unparse(node.args)
        if not args.startswith("("):
            args = f"({args})"
        returns = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
        signature = f"{prefix}def {node.name}{args}{returns}"
        self._add(node, kind, signature)
        self.stack.append((node.name, kind))
        self.generic_visit(node)
        self.stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node, "")

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node, "async ")


class _ReferenceCollector(ast.NodeVisitor):
    def __init__(self, path: str, name: str, source_lines: list[str]) -> None:
        self.path = path
        self.name = name
        self.source_lines = source_lines
        self.references: list[Reference] = []

    def _add(self, line: int, kind: Literal["name", "attribute"]) -> None:
        context = self.source_lines[line - 1].strip() if 0 < line <= len(self.source_lines) else ""
        self.references.append(Reference(self.path, line, kind, redact(context, 200)))

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load) and node.id == self.name:
            self._add(node.lineno, "name")
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr == self.name:
            self._add(node.lineno, "attribute")
        self.generic_visit(node)


def find_references(
    workspace: Path,
    name: str,
    *,
    max_results: int = 100,
    max_files: int = 1000,
    max_file_bytes: int = 500_000,
    denied_paths: tuple[str, ...] = (),
) -> tuple[Reference, ...]:
    if not name.strip():
        raise SymbolIndexError("reference name must be non-empty")
    if max_results < 1 or max_results > 500 or max_files < 1 or max_file_bytes < 1:
        raise SymbolIndexError("reference limits must be positive")
    try:
        root = workspace.expanduser().resolve(strict=True)
    except OSError as exc:
        raise SymbolIndexError("workspace does not exist") from exc
    if not root.is_dir():
        raise SymbolIndexError("workspace must be a directory")
    references: list[Reference] = []
    files_seen = 0
    for path in sorted(root.rglob("*.py")):
        relative_parts = path.relative_to(root).parts
        relative_path = Path(*relative_parts).as_posix()
        if any(part in _IGNORED_DIRS for part in relative_parts):
            continue
        if any(fnmatch.fnmatch(relative_path, pattern) for pattern in denied_paths):
            continue
        if path.is_symlink() or not path.is_file():
            continue
        files_seen += 1
        if files_seen > max_files:
            raise SymbolIndexError("workspace exceeds reference file limit")
        if path.stat().st_size > max_file_bytes:
            continue
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
        except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
            continue
        collector = _ReferenceCollector(Path(*relative_parts).as_posix(), name, source.splitlines())
        collector.visit(tree)
        references.extend(collector.references)
    references.sort(key=lambda item: (item.path, item.line, item.kind, item.context))
    return tuple(references[:max_results])


@dataclass(frozen=True)
class SymbolIndex:
    symbols: tuple[Symbol, ...]

    @classmethod
    def build(
        cls,
        workspace: Path,
        *,
        max_files: int = 1000,
        max_file_bytes: int = 500_000,
        max_symbols: int = 20_000,
        denied_paths: tuple[str, ...] = (),
    ) -> SymbolIndex:
        if min(max_files, max_file_bytes, max_symbols) < 1:
            raise SymbolIndexError("index limits must be positive")
        try:
            root = workspace.expanduser().resolve(strict=True)
        except OSError as exc:
            raise SymbolIndexError("workspace does not exist") from exc
        if not root.is_dir():
            raise SymbolIndexError("workspace must be a directory")
        files_seen = 0
        collected: list[Symbol] = []
        for path in sorted(root.rglob("*.py")):
            relative_parts = path.relative_to(root).parts
            relative_path = Path(*relative_parts).as_posix()
            if any(part in _IGNORED_DIRS for part in relative_parts):
                continue
            if any(fnmatch.fnmatch(relative_path, pattern) for pattern in denied_paths):
                continue
            if path.is_symlink() or not path.is_file():
                continue
            files_seen += 1
            if files_seen > max_files:
                raise SymbolIndexError("workspace exceeds index file limit")
            if path.stat().st_size > max_file_bytes:
                continue
            try:
                source = path.read_text(encoding="utf-8")
                tree = ast.parse(source, filename=str(path))
            except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
                continue
            collector = _Collector(Path(*relative_parts).as_posix())
            collector.visit(tree)
            collected.extend(collector.symbols)
            if len(collected) > max_symbols:
                raise SymbolIndexError("workspace exceeds symbol limit")
        collected.sort(key=lambda item: (item.path, item.line, item.qualified_name))
        return cls(tuple(collected))

    def search(
        self,
        query: str,
        *,
        kinds: tuple[str, ...] | list[str] | None = None,
        path_prefix: str | None = None,
        max_results: int = 50,
    ) -> tuple[Symbol, ...]:
        if not query.strip():
            raise SymbolIndexError("query must be non-empty")
        if max_results < 1 or max_results > 200:
            raise SymbolIndexError("max_results must be between 1 and 200")
        if kinds is not None and (
            not kinds or any(kind not in VALID_KINDS for kind in kinds)
        ):
            raise SymbolIndexError("kinds must be a non-empty subset of class, function, method")
        needle = query.strip().casefold()
        ranked: list[tuple[int, Symbol]] = []
        for symbol in self.symbols:
            if kinds is not None and symbol.kind not in kinds:
                continue
            if path_prefix is not None and not symbol.path.startswith(path_prefix):
                continue
            name = symbol.name.casefold()
            qualified = symbol.qualified_name.casefold()
            signature = symbol.signature.casefold()
            if name == needle:
                rank = 0
            elif qualified == needle:
                rank = 1
            elif name.startswith(needle):
                rank = 2
            elif qualified.startswith(needle):
                rank = 3
            elif needle in qualified or needle in signature:
                rank = 4
            else:
                continue
            ranked.append((rank, symbol))
        ranked.sort(
            key=lambda item: (
                item[0],
                item[1].path,
                item[1].line,
                item[1].qualified_name,
            )
        )
        return tuple(symbol for _, symbol in ranked[:max_results])

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "symbols": [symbol.to_dict() for symbol in self.symbols],
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> SymbolIndex:
        if payload.get("schema_version") != 1:
            raise SymbolIndexError("unsupported symbol index schema")
        raw = payload.get("symbols")
        if not isinstance(raw, list) or len(raw) > 100_000:
            raise SymbolIndexError("symbol list is invalid")
        symbols: list[Symbol] = []
        for item in raw:
            if not isinstance(item, dict):
                raise SymbolIndexError("symbol entry is invalid")
            name = item.get("name")
            qualified = item.get("qualified_name")
            kind = item.get("kind")
            path = item.get("path")
            line = item.get("line")
            end_line = item.get("end_line")
            signature = item.get("signature")
            if (
                not isinstance(name, str)
                or not name
                or not isinstance(qualified, str)
                or not qualified
                or kind not in VALID_KINDS
                or not isinstance(path, str)
                or not path
                or path.startswith("/")
                or ".." in Path(path).parts
                or not isinstance(line, int)
                or isinstance(line, bool)
                or not isinstance(end_line, int)
                or isinstance(end_line, bool)
                or line < 1
                or end_line < line
                or not isinstance(signature, str)
                or len(signature) > 1000
            ):
                raise SymbolIndexError("symbol entry is invalid")
            symbols.append(Symbol(name, qualified, kind, path, line, end_line, signature))
        return cls(tuple(symbols))

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

    @classmethod
    def load(cls, path: Path) -> SymbolIndex:
        if path.is_symlink() or not path.is_file():
            raise SymbolIndexError("symbol index file must be a regular file")
        try:
            if path.stat().st_size > MAX_SYMBOL_INDEX_BYTES:
                raise SymbolIndexError("symbol index file exceeds size limit")
            payload = json.loads(path.read_text(encoding="utf-8"))
        except SymbolIndexError:
            raise
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SymbolIndexError("symbol index file is invalid") from exc
        if not isinstance(payload, dict):
            raise SymbolIndexError("symbol index must be a JSON object")
        return cls.from_dict(payload)
