"""Versioned skill metadata; skills describe workflows but never execute themselves."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SkillManifest:
    skill_id: str
    version: str
    summary: str
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    permissions: tuple[str, ...]
    evaluation_refs: tuple[str, ...]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SkillManifest:
        required = ("skill_id", "version", "summary", "inputs", "outputs", "permissions", "evaluation_refs")
        if any(key not in data for key in required):
            raise ValueError("skill manifest is missing required fields")
        skill_id, version, summary = data["skill_id"], data["version"], data["summary"]
        if not all(isinstance(value, str) and value for value in (skill_id, version, summary)):
            raise ValueError("skill id, version, and summary must be non-empty strings")
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{1,63}", skill_id):
            raise ValueError("skill_id must be a lowercase stable identifier")
        if not re.fullmatch(r"\d+\.\d+\.\d+", version):
            raise ValueError("skill version must use semantic version syntax")
        collections = [data[name] for name in ("inputs", "outputs", "permissions", "evaluation_refs")]
        if any(not isinstance(items, list) or not all(isinstance(item, str) for item in items) for items in collections):
            raise ValueError("skill list fields must be arrays of strings")
        return cls(skill_id, version, summary, *[tuple(items) for items in collections])

    @classmethod
    def load(cls, path: Path) -> SkillManifest:
        if path.is_symlink() or not path.is_file():
            raise ValueError("skill manifest must be a regular file")
        try:
            if path.stat().st_size > 64_000:
                raise ValueError("skill manifest exceeds size limit")
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            raise
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("skill manifest is invalid") from exc
        if not isinstance(data, dict):
            raise TypeError("skill manifest must be a JSON object")
        return cls.from_dict(data)


class SkillCatalog:
    """Load manifests by a stable ID from one explicitly selected directory."""

    def __init__(self, root: Path, max_manifests: int = 256) -> None:
        self.root = root.expanduser().resolve(strict=True)
        self.max_manifests = max_manifests
        if not self.root.is_dir() or max_manifests < 1:
            raise ValueError("skill catalog requires a directory and positive limit")

    def list(self) -> tuple[SkillManifest, ...]:
        paths = sorted(self.root.glob("*.json"))
        if len(paths) > self.max_manifests:
            raise ValueError("skill catalog exceeds manifest count limit")
        manifests: list[SkillManifest] = []
        seen: set[str] = set()
        for path in paths:
            resolved = path.resolve(strict=True)
            try:
                resolved.relative_to(self.root)
            except ValueError as exc:
                raise ValueError("skill manifest escapes catalog root") from exc
            if path.is_symlink():
                raise ValueError("skill manifest symlinks are not allowed")
            manifest = SkillManifest.load(path)
            if manifest.skill_id in seen:
                raise ValueError("duplicate skill id")
            seen.add(manifest.skill_id)
            manifests.append(manifest)
        return tuple(manifests)

    def get(self, skill_id: str) -> SkillManifest:
        for manifest in self.list():
            if manifest.skill_id == skill_id:
                return manifest
        raise KeyError(skill_id)
