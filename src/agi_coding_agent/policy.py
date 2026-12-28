"""Default-deny capability policy."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


class PolicyViolation(PermissionError):
    """Raised when an operation leaves the approved capability boundary."""


@dataclass(frozen=True)
class Policy:
    allow_write: bool = False
    allow_shell: bool = False
    allow_network: bool = False

    def workspace_path(self, workspace: Path, candidate: str | Path) -> Path:
        root = workspace.expanduser().resolve()
        path = (root / candidate).resolve() if not Path(candidate).is_absolute() else Path(candidate).resolve()
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise PolicyViolation("path is outside the approved workspace") from exc
        return path

    def require_write(self) -> None:
        if not self.allow_write:
            raise PolicyViolation("write capability is disabled by policy")

    def require_shell(self) -> None:
        if not self.allow_shell:
            raise PolicyViolation("shell capability is disabled by policy")

    def require_network(self) -> None:
        if not self.allow_network:
            raise PolicyViolation("network capability is disabled by policy")
