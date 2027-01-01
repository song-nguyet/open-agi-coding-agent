"""Deterministic repository architecture overview combining index, symbols, imports, and safety scan."""

from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .imports import ImportGraph
from .injection import InjectionScanner
from .secrets import SecretScanner
from .symbols import SymbolIndex

_IGNORED_DIRS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}


class RepositoryOverviewError(ValueError):
    """Raised when repository overview analysis fails."""


@dataclass(frozen=True)
class RepositoryOverview:
    schema_version: int
    file_count: int
    language_counts: tuple[tuple[str, int], ...]
    symbol_count: int
    import_edge_count: int
    cycles: tuple[tuple[str, ...], ...]
    injection_findings: tuple[dict[str, Any], ...]
    secret_findings: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "file_count": self.file_count,
            "language_counts": [
                {"extension": extension, "count": count}
                for extension, count in self.language_counts
            ],
            "symbol_count": self.symbol_count,
            "import_edge_count": self.import_edge_count,
            "cycles": [list(cycle) for cycle in self.cycles],
            "injection_findings": list(self.injection_findings),
            "secret_findings": list(self.secret_findings),
        }

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )


def analyze_repository(
    workspace: Path,
    *,
    max_files: int = 5000,
    max_file_bytes: int = 500_000,
    scan_for_injection: bool = False,
    scan_for_secrets: bool = False,
    denied_paths: tuple[str, ...] = (),
) -> RepositoryOverview:
    if max_files < 1 or max_file_bytes < 1:
        raise RepositoryOverviewError("overview limits must be positive")
    try:
        root = workspace.expanduser().resolve(strict=True)
    except OSError as exc:
        raise RepositoryOverviewError("workspace does not exist") from exc
    if not root.is_dir():
        raise RepositoryOverviewError("workspace must be a directory")
    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        relative_parts = path.relative_to(root).parts
        relative_path = Path(*relative_parts).as_posix()
        if any(part in _IGNORED_DIRS for part in relative_parts):
            continue
        if any(fnmatch.fnmatch(relative_path, pattern) for pattern in denied_paths):
            continue
        if path.is_symlink():
            continue
        if path.is_file():
            files.append(path)
            if len(files) > max_files:
                raise RepositoryOverviewError("workspace exceeds overview file limit")
    counts: dict[str, int] = {}
    for path in files:
        extension = path.suffix.lstrip(".") or "none"
        counts[extension] = counts.get(extension, 0) + 1
    symbols = SymbolIndex.build(
        root, max_file_bytes=max_file_bytes, denied_paths=denied_paths
    )
    graph = ImportGraph.build(
        root, max_file_bytes=max_file_bytes, denied_paths=denied_paths
    )
    findings: list[dict[str, Any]] = []
    secret_findings: list[dict[str, Any]] = []
    if scan_for_injection or scan_for_secrets:
        injection_scanner = InjectionScanner()
        secret_scanner = SecretScanner()
        scanned_chars = 0
        for path in files[:50]:
            if (
                (len(findings) >= 20 and len(secret_findings) >= 20)
                or scanned_chars >= 20_000
            ):
                break
            if path.stat().st_size > 20_000:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            text = text[:2000]
            scanned_chars += len(text)
            relative = path.relative_to(root).as_posix()
            if scan_for_injection and len(findings) < 20:
                for finding in injection_scanner.scan(
                    text, max_findings=20 - len(findings), source=relative
                ):
                    findings.append(finding.to_dict())
            if scan_for_secrets and len(secret_findings) < 20:
                for secret in secret_scanner.scan(
                    text, max_findings=20 - len(secret_findings)
                ):
                    payload = secret.to_dict()
                    payload["source"] = relative
                    secret_findings.append(payload)
    return RepositoryOverview(
        schema_version=1,
        file_count=len(files),
        language_counts=tuple(sorted(counts.items())),
        symbol_count=len(symbols.symbols),
        import_edge_count=len(graph.edges),
        cycles=graph.cycles(),
        injection_findings=tuple(findings),
        secret_findings=tuple(secret_findings),
    )
