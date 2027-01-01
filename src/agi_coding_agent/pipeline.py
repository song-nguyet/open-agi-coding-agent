"""Offline issue -> verified fix -> draft PR preview pipeline."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

from .execution import SandboxFactory
from .github_draft import DraftPreview, IssueInput, preview_from_issue
from .policy import Policy
from .provider import ModelProvider
from .reviewer import DiffReviewer, ReviewDecision
from .runtime import Pricing
from .tracing import redact
from .verified_runner import VerifiedCodingRunner, VerifiedRunResult, VerifyCommand

MAX_PATCH_IN_BODY = 4_000


@dataclass(frozen=True)
class FixPipelineResult:
    schema_version: int
    status: Literal["passed", "failed"]
    verified: VerifiedRunResult
    preview: DraftPreview | None
    diff: str
    changed_files: tuple[tuple[str, str], ...]
    review: ReviewDecision | None = None

    def to_dict(self) -> dict[str, Any]:
        preview: dict[str, Any] | None = None
        if self.preview is not None:
            preview = {
                "repository": self.preview.repository,
                "base": self.preview.base,
                "head": self.preview.head,
                "title": self.preview.title,
                "body": self.preview.body,
                "draft": self.preview.draft,
                "fingerprint": self.preview.fingerprint(),
            }
        return {
            "schema_version": self.schema_version,
            "status": self.status,
            "verified": self.verified.to_dict(),
            "preview": preview,
            "diff": self.diff,
            "changed_files": [list(item) for item in self.changed_files],
            "review": self.review.to_dict() if self.review is not None else None,
        }

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )


class DraftFixPipeline:
    """Run a verified fix attempt and produce an offline draft PR preview on success."""

    def __init__(
        self,
        *,
        workspace: Path,
        provider: ModelProvider,
        policy: Policy,
        checkpoints_dir: Path,
        verify_commands: tuple[VerifyCommand, ...] | list[VerifyCommand],
        issue: IssueInput,
        head: str,
        base: str = "main",
        max_attempts: int = 3,
        max_steps: int = 8,
        max_tokens: int = 4096,
        timeout_seconds: float = 120.0,
        check_timeout_seconds: float = 120.0,
        restore_on_failure: bool = True,
        sandbox_factory: SandboxFactory | None = None,
        context_provider: Callable[[str], str] | None = None,
        reviewer: DiffReviewer | None = None,
        trace_path: Path | None = None,
        pricing: Pricing | None = None,
        max_cost_usd: float | None = None,
        max_total_cost_usd: float | None = None,
        max_context_chars: int | None = None,
        extended_tools: bool = True,
    ) -> None:
        self.issue = issue
        self.reviewer = reviewer
        self._base_preview = preview_from_issue(issue, head, base)
        self.runner = VerifiedCodingRunner(
            workspace=workspace,
            provider=provider,
            policy=policy,
            checkpoints_dir=checkpoints_dir,
            verify_commands=verify_commands,
            max_attempts=max_attempts,
            max_steps=max_steps,
            max_tokens=max_tokens,
            timeout_seconds=timeout_seconds,
            check_timeout_seconds=check_timeout_seconds,
            restore_on_failure=restore_on_failure,
            sandbox_factory=sandbox_factory,
            context_provider=context_provider,
            trace_path=trace_path,
            pricing=pricing,
            max_cost_usd=max_cost_usd,
            max_total_cost_usd=max_total_cost_usd,
            max_context_chars=max_context_chars,
            extended_tools=extended_tools,
        )

    def run(self) -> FixPipelineResult:
        prompt = (
            "Resolve this issue in the repository with a minimal, reviewable change.\n\n"
            f"Issue title: {redact(self.issue.title, 500)}\n\n"
            f"{redact(self.issue.body, 8_000)}\n\n"
            "Ensure configured verification commands pass."
        )
        checkpoint = self.runner.checkpoints.create()
        verified = self.runner.run(prompt)
        changed_files = self.runner.checkpoints.diff(checkpoint.checkpoint_id)
        if verified.status != "passed":
            return FixPipelineResult(1, "failed", verified, None, "", changed_files)
        patch = self.runner.checkpoints.patch(checkpoint.checkpoint_id)
        review = None
        if self.reviewer is not None:
            review = self.reviewer.review(
                f"{self.issue.title}\n\n{self.issue.body}", patch, changed_files
            )
            if not review.approved:
                self.runner.checkpoints.restore(checkpoint.checkpoint_id)
                return FixPipelineResult(
                    1, "failed", verified, None, patch, changed_files, review
                )
        body = self._build_body(verified, changed_files, patch)
        preview = replace(self._base_preview, body=body)
        return FixPipelineResult(1, "passed", verified, preview, patch, changed_files, review)

    def _build_body(
        self,
        verified: VerifiedRunResult,
        changed_files: tuple[tuple[str, str], ...],
        patch: str,
    ) -> str:
        lines = [self._base_preview.body, "", "## Agent verification", ""]
        checks = verified.attempts[-1].checks if verified.attempts else ()
        if checks:
            for check in checks:
                status = "passed" if check.passed else "failed"
                lines.append(f"- `{check.name}`: {status} (exit_code={check.exit_code})")
        else:
            lines.append("- No verification checks were recorded.")
        lines.append(f"- Attempts: {len(verified.attempts)}")
        lines.extend(["", "### Changed files", ""])
        if changed_files:
            lines.extend(f"- {status} {path}" for status, path in changed_files)
        else:
            lines.append("- No file changes detected.")
        if patch:
            lines.extend(
                [
                    "",
                    "### Diff",
                    "",
                    "```diff",
                    patch[:MAX_PATCH_IN_BODY].rstrip(),
                    "```",
                ]
            )
        return "\n".join(lines)
