"""Default-deny capability policy."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from pathlib import Path

DEFAULT_ALLOWED_COMMANDS: tuple[str, ...] = ("python", "python3", "pytest", "ruff", "mypy")


class PolicyViolation(PermissionError):
    """Raised when an operation leaves the approved capability boundary."""


@dataclass(frozen=True)
class Policy:
    allow_write: bool = False
    allow_shell: bool = False
    allow_network: bool = False
    allowed_commands: tuple[str, ...] = DEFAULT_ALLOWED_COMMANDS
    max_output_bytes: int = 64_000
    max_file_bytes: int = 1_000_000
    denied_paths: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for pattern in self.denied_paths:
            if (
                not pattern
                or pattern.startswith("/")
                or "\\" in pattern
                or ".." in Path(pattern).parts
            ):
                raise ValueError("denied path patterns must be relative workspace patterns")

    def workspace_path(self, workspace: Path, candidate: str | Path) -> Path:
        root = workspace.expanduser().resolve(strict=True)
        raw = Path(candidate)
        path = (root / raw) if not raw.is_absolute() else raw
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise PolicyViolation("path is outside the approved workspace") from exc
        current = root
        for part in path.relative_to(root).parts:
            current = current / part
            if current.is_symlink():
                raise PolicyViolation("symlink paths are not allowed")
        resolved = path.resolve(strict=False)
        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise PolicyViolation("path resolves outside the approved workspace") from exc
        relative = resolved.relative_to(root).as_posix()
        if any(fnmatch.fnmatch(relative, pattern) for pattern in self.denied_paths):
            raise PolicyViolation("path is denied by policy")
        return resolved

    def require_write(self) -> None:
        if not self.allow_write:
            raise PolicyViolation("write capability is disabled by policy")

    def require_shell(self) -> None:
        if not self.allow_shell:
            raise PolicyViolation("shell capability is disabled by policy")

    def require_network(self) -> None:
        if not self.allow_network:
            raise PolicyViolation("network capability is disabled by policy")
