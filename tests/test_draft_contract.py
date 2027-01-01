from dataclasses import replace

import pytest

from agi_coding_agent.github_draft import (
    Approval,
    IssueInput,
    preview_from_issue,
    submit_approved_draft,
)
from agi_coding_agent.policy import Policy


class RecordingTransport:
    def __init__(self) -> None:
        self.calls = 0
        self.payload = None

    def create_draft(self, preview):
        self.calls += 1
        self.payload = preview
        return "https://github.com/example/repo/pull/1"


def test_draft_contract_sends_exact_payload_and_draft_true() -> None:
    preview = preview_from_issue(IssueInput("example/repo", 1, "Fix", "body"), "agent/fix")
    transport = RecordingTransport()
    url = submit_approved_draft(
        preview,
        Approval(preview.fingerprint(), "operator@example"),
        Policy(allow_network=True),
        transport,
    )
    assert url.endswith("/1")
    assert transport.calls == 1
    assert transport.payload == preview
    assert transport.payload.draft is True


def test_draft_contract_rejects_mutated_payload_and_non_draft() -> None:
    preview = preview_from_issue(IssueInput("example/repo", 1, "Fix", "body"), "agent/fix")
    transport = RecordingTransport()
    approval = Approval(preview.fingerprint(), "operator")
    mutated = replace(preview, body=preview.body + " changed")
    with pytest.raises(PermissionError):
        submit_approved_draft(mutated, approval, Policy(allow_network=True), transport)
    with pytest.raises(ValueError):
        submit_approved_draft(replace(preview, draft=False), approval, Policy(allow_network=True), transport)
    assert transport.calls == 0


@pytest.mark.parametrize(
    "head",
    ("../escape", "agent//bad", "/foo", "foo/", ".foo", "agent/.hidden", "foo.lock", "agent/foo.lock", "-foo", "foo.", "@", "foo..bar"),
)
def test_draft_contract_rejects_unsafe_refs(head: str) -> None:
    issue = IssueInput("example/repo", 1, "Fix", "body")
    with pytest.raises(ValueError):
        preview_from_issue(issue, head)


@pytest.mark.parametrize("repository", ("example", "a/b/c", " owner/repo", "owner/repo ", "owner/", "/repo", ".owner/repo"))
def test_draft_contract_rejects_invalid_repository(repository: str) -> None:
    issue = IssueInput(repository, 1, "Fix", "body")
    with pytest.raises(ValueError):
        preview_from_issue(issue, "agent/fix")


def test_draft_preview_redacts_issue_secrets() -> None:
    token = "ghp_" + "S" * 30
    preview = preview_from_issue(
        IssueInput("example/repo", 7, f"Fix {token}", f"Details api_key=sk-secret-value {token}"),
        "agent/fix",
    )
    dumped = preview.title + "\n" + preview.body
    assert token not in dumped
    assert "sk-secret-value" not in dumped
    assert "[REDACTED]" in dumped
