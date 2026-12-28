"""Verification adapters for approved, workspace-scoped commands."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .tools import ShellResult, WorkspaceTools


@dataclass(frozen=True)
class VerificationResult:
    name: str
    passed: bool
    exit_code: int | None
    output: str


class Verifier:
    """Run explicitly configured checks and return bounded results."""

    def __init__(self, workspace: Path, tools: WorkspaceTools | None = None) -> None:
        self.tools = tools or WorkspaceTools(workspace)

    def command(self, name: str, argv: list[str]) -> VerificationResult:
        result: ShellResult = self.tools.run_shell(argv)
        return VerificationResult(
            name=name,
            passed=result.returncode == 0 and not result.timed_out,
            exit_code=result.returncode,
            output=result.output,
        )
