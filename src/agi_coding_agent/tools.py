"""Workspace-scoped tools; privileged operations are disabled by default."""

from __future__ import annotations

from pathlib import Path

from .policy import Policy


class WorkspaceTools:
    def __init__(self, workspace: Path, policy: Policy | None = None) -> None:
        self.workspace = workspace.expanduser().resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.policy = policy or Policy()

    def read_file(self, relative_path: str) -> str:
        path = self.policy.workspace_path(self.workspace, relative_path)
        return path.read_text(encoding="utf-8")

    def write_file(self, relative_path: str, content: str) -> None:
        self.policy.require_write()
        path = self.policy.workspace_path(self.workspace, relative_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def run_shell(self, argv: list[str]) -> None:
        self.policy.require_shell()
        if not argv or any(not part or "\x00" in part for part in argv):
            raise ValueError("argv must contain non-empty strings")
        raise NotImplementedError("shell execution is reserved for the sandbox implementation")
