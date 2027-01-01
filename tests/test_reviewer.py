import json

import pytest

from agi_coding_agent.provider import ProviderResponse
from agi_coding_agent.reviewer import DiffReviewer, ReviewerError


class CapturingProvider:
    def __init__(self, response: str) -> None:
        self.response = response
        self.prompts: list[str] = []

    def complete(self, task, context):
        del context
        self.prompts.append(task.prompt)
        return ProviderResponse(self.response, tokens_used=7, done=True)


def test_reviewer_approves_and_parses_summary() -> None:
    provider = CapturingProvider("APPROVE: change is minimal and verified")
    reviewer = DiffReviewer(provider)
    decision = reviewer.review("Fix add", "--- a/a.py\n+++ b/a.py\n+return a + b\n", (("modified", "a.py"),))
    assert decision.approved is True
    assert decision.verdict == "approve"
    assert "minimal and verified" in decision.summary
    assert decision.tokens_used == 7
    assert "a.py" in provider.prompts[0]
    assert "modified" in provider.prompts[0]
    assert "untrusted" in provider.prompts[0].lower()


def test_reviewer_requests_changes_and_fails_closed_on_invalid_output() -> None:
    changes = DiffReviewer(CapturingProvider("REQUEST_CHANGES: missing regression test"))
    decision = changes.review("Fix", "+return a + b\n", (("modified", "a.py"),))
    assert decision.approved is False
    assert decision.verdict == "request_changes"
    assert "missing regression test" in decision.summary

    invalid = DiffReviewer(CapturingProvider("I am not sure"))
    fallback = invalid.review("Fix", "+return a + b\n", (("modified", "a.py"),))
    assert fallback.approved is False
    assert fallback.verdict == "invalid"

    invalid_json = DiffReviewer(CapturingProvider(""))
    empty = invalid_json.review("Fix", "+x\n", (("modified", "a.py"),))
    assert empty.approved is False
    assert empty.verdict == "invalid"


def test_reviewer_redacts_diff_and_validates_inputs() -> None:
    provider = CapturingProvider("APPROVE: ok")
    reviewer = DiffReviewer(provider, max_diff_chars=80)
    decision = reviewer.review("Fix", "+api_key = 'sk-secret-value'\n" + "+x\n" * 100, ())
    assert "sk-secret-value" not in provider.prompts[0]
    assert "[REDACTED]" in provider.prompts[0]
    assert len(provider.prompts[0]) < 1000
    assert decision.approved is True
    with pytest.raises(ReviewerError):
        reviewer.review("Fix", "", ())
    with pytest.raises(ReviewerError):
        reviewer.review("", "+x", ())
    with pytest.raises(ReviewerError):
        DiffReviewer(provider, max_steps=0)


def test_reviewer_reports_redacted_export() -> None:
    reviewer = DiffReviewer(CapturingProvider("APPROVE: api_key=sk-secret-value"))
    decision = reviewer.review("Fix", "+x\n", (("modified", "a.py"),))
    payload = decision.to_dict()
    assert "sk-secret-value" not in json.dumps(payload)
    assert payload["approved"] is True


def test_reviewer_redacts_request_and_rejects_nonfinite_budgets() -> None:
    from agi_coding_agent.runtime import Pricing

    provider = CapturingProvider("APPROVE: ok")
    reviewer = DiffReviewer(provider)
    secret = "ghp_" + "J" * 30
    reviewer.review(
        f"Fix issue leaking {secret} and api_key=sk-secret-value",
        "+x\n",
        (("modified", "a.py"),),
    )
    assert secret not in provider.prompts[0]
    assert "sk-secret-value" not in provider.prompts[0]
    assert "[REDACTED]" in provider.prompts[0]
    for bad in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ReviewerError):
            DiffReviewer(provider, timeout_seconds=bad)
        with pytest.raises(ReviewerError):
            DiffReviewer(provider, pricing=Pricing(1.0, 1.0), max_cost_usd=bad)
