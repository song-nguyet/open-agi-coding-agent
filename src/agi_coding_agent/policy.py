"""Default-deny capability policy."""

from __future__ import annotations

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
