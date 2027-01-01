"""Offline GitHub draft preview and approval-bound transport interface.

This module never pushes branches, merges pull requests, or marks drafts ready.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Protocol

from .policy import Policy
from .tracing import redact


@dataclass(frozen=True)
class IssueInput:
    repository: str
    number: int
    title: str
    body: str


@dataclass(frozen=True)
class DraftPreview:
    repository: str
    base: str
    head: str
    title: str
    body: str
    draft: bool = True

    def fingerprint(self) -> str:
        content = "\0".join((self.repository, self.base, self.head, self.title, self.body, str(self.draft)))
        return hashlib.sha256(content.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Approval:
    fingerprint: str
    operator: str


class PullRequestTransport(Protocol):
    def create_draft(self, preview: DraftPreview) -> str:
        """Create a draft PR and return a URL; implementations must not log credentials."""
        ...


_REPOSITORY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}/[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_REF_PATTERN = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")


def _valid_ref(ref: str) -> bool:
    if not _REF_PATTERN.fullmatch(ref):
        return False
    if ref in {".", "..", "@"} or ref.startswith(("-", "/", ".")) or ref.endswith(("/", ".", ".lock")):
        return False
    if ".." in ref or "//" in ref or "@{" in ref:
        return False
    return all(component and not component.startswith(".") for component in ref.split("/"))


def preview_from_issue(issue: IssueInput, head: str, base: str = "main") -> DraftPreview:
    if not _REPOSITORY_PATTERN.fullmatch(issue.repository):
        raise ValueError("repository must use owner/name format")
    if issue.number < 1 or not head or not base or head == base:
        raise ValueError("issue number and distinct branch refs are required")
    if not _valid_ref(head) or not _valid_ref(base):
        raise ValueError("branch refs contain unsupported characters")
    title = redact(issue.title.strip(), 200)
    issue_ref = f"{issue.repository}#{issue.number}"
    safe_body = redact(issue.body, 8000)
    body = f"## Summary\n\nProposed changes for {issue_ref}.\n\n## Source issue\n\n{issue_ref}\n\n## Verification\n\n- [ ] CI passes\n- [ ] Human review completed\n\n---\n\n{safe_body}"
    if not title:
        title = f"Draft implementation for {issue_ref}"
    return DraftPreview(issue.repository, base, head, title, body, draft=True)


def submit_approved_draft(
    preview: DraftPreview,
    approval: Approval,
    policy: Policy,
    transport: PullRequestTransport,
) -> str:
    """Submit only the exact preview that an operator approved."""
    if not preview.draft:
        raise ValueError("only draft pull requests are allowed")
    if not approval.operator.strip() or approval.fingerprint != preview.fingerprint():
        raise PermissionError("approval does not match this exact draft preview")
    policy.require_network()
    return transport.create_draft(preview)
