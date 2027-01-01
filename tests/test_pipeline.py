import subprocess
from pathlib import Path

import pytest

from agi_coding_agent.github_draft import IssueInput
from agi_coding_agent.pipeline import DraftFixPipeline, FixPipelineResult
from agi_coding_agent.policy import Policy
from agi_coding_agent.provider import ProviderResponse
from agi_coding_agent.registry import ToolCall
from agi_coding_agent.sandbox import SandboxResult
from agi_coding_agent.verified_runner import VerifyCommand


class LocalSandbox:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace

    def run(self, argv: list[str]) -> SandboxResult:
        completed = subprocess.run(
            argv, cwd=self.workspace, capture_output=True, text=True, check=False
        )
        return SandboxResult(completed.returncode, completed.stdout + completed.stderr, False)


class FixProvider:
    def __init__(self, body: str = "a + b") -> None:
        self.body = body
        self.calls = 0

    def complete(self, task, context):
        del task, context
        self.calls += 1
        if self.calls % 2 == 1:
            return ProviderResponse(
                "",
                tokens_used=2,
                done=False,
                tool_calls=(
                    ToolCall(
                        f"c{self.calls}",
                        "replace_in_file",
                        {
                            "path": "calc.py",
                            "old_text": "return a - b",
                            "new_text": f"return {self.body}",
                        },
                    ),
                ),
            )
        return ProviderResponse("done", tokens_used=1, done=True)


def _setup(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    return ws


def _policy() -> Policy:
    return Policy(allow_write=True, allow_shell=True, allowed_commands=("python",))


def test_pipeline_produces_verified_draft_preview_and_diff(tmp_path: Path) -> None:
    ws = _setup(tmp_path)
    pipeline = DraftFixPipeline(
        workspace=ws,
        provider=FixProvider(),
        policy=_policy(),
        checkpoints_dir=tmp_path / "cp",
        verify_commands=[
            VerifyCommand("calc", ("python", "-c", "from calc import add; assert add(2, 3) == 5"))
        ],
        issue=IssueInput("example/repo", 1, "Fix add", "calc.add should return the sum"),
        head="agent/fix-add",
        sandbox_factory=LocalSandbox,
    )
    result = pipeline.run()
    assert isinstance(result, FixPipelineResult)
    assert result.status == "passed"
    assert result.verified.status == "passed"
    assert result.preview is not None
    assert result.preview.draft is True
    assert result.preview.repository == "example/repo"
    assert "Agent verification" in result.preview.body
    assert "calc" in result.preview.body
    assert "modified calc.py" in result.preview.body
    assert (result.preview.base, result.preview.head) == ("main", "agent/fix-add")
    assert "def add(a, b):" in result.preview.body
    assert result.diff
    assert "-    return a - b" in result.diff
    assert "+    return a + b" in result.diff
    assert result.changed_files == (("modified", "calc.py"),)
    dumped = result.preview.fingerprint()
    assert dumped


def test_pipeline_failure_restores_workspace_and_has_no_preview(tmp_path: Path) -> None:
    ws = _setup(tmp_path)
    pipeline = DraftFixPipeline(
        workspace=ws,
        provider=FixProvider(body="a * b"),
        policy=_policy(),
        checkpoints_dir=tmp_path / "cp",
        verify_commands=[
            VerifyCommand("calc", ("python", "-c", "from calc import add; assert add(2, 3) == 5"))
        ],
        issue=IssueInput("example/repo", 1, "Fix add", "body"),
        head="agent/fix-add",
        max_attempts=1,
        sandbox_factory=LocalSandbox,
    )
    result = pipeline.run()
    assert result.status == "failed"
    assert result.preview is None
    assert result.verified.restored is True
    assert (ws / "calc.py").read_text(encoding="utf-8") == "def add(a, b):\n    return a - b\n"
    assert result.changed_files == ()
    assert result.diff == ""


class StaticProvider:
    def __init__(self, response: str) -> None:
        self.response = response

    def complete(self, task, context):
        del task, context
        return ProviderResponse(self.response, tokens_used=1, done=True)


def test_pipeline_reviewer_approval_keeps_preview_and_rejection_restores(tmp_path: Path) -> None:
    from agi_coding_agent.reviewer import DiffReviewer

    ws = _setup(tmp_path)
    approved = DraftFixPipeline(
        workspace=ws,
        provider=FixProvider(),
        policy=_policy(),
        checkpoints_dir=tmp_path / "cp1",
        verify_commands=[
            VerifyCommand("calc", ("python", "-c", "from calc import add; assert add(2, 3) == 5"))
        ],
        issue=IssueInput("example/repo", 1, "Fix add", "body"),
        head="agent/fix-add",
        sandbox_factory=LocalSandbox,
        reviewer=DiffReviewer(StaticProvider("APPROVE: looks good")),
    ).run()
    assert approved.status == "passed"
    assert approved.review is not None and approved.review.approved is True
    assert approved.preview is not None

    ws2 = tmp_path / "ws2"
    ws2.mkdir()
    (ws2 / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    rejected = DraftFixPipeline(
        workspace=ws2,
        provider=FixProvider(),
        policy=_policy(),
        checkpoints_dir=tmp_path / "cp2",
        verify_commands=[
            VerifyCommand("calc", ("python", "-c", "from calc import add; assert add(2, 3) == 5"))
        ],
        issue=IssueInput("example/repo", 1, "Fix add", "body"),
        head="agent/fix-add",
        sandbox_factory=LocalSandbox,
        reviewer=DiffReviewer(StaticProvider("REQUEST_CHANGES: add a test")),
    ).run()
    assert rejected.status == "failed"
    assert rejected.preview is None
    assert rejected.review is not None and rejected.review.approved is False
    assert rejected.review.summary == "add a test"
    assert (ws2 / "calc.py").read_text(encoding="utf-8") == "def add(a, b):\n    return a - b\n"


def test_reviewer_reports_input_output_and_cost_metrics(tmp_path: Path) -> None:
    from agi_coding_agent.reviewer import DiffReviewer

    class ReviewProvider:
        def complete(self, task, context):
            del task, context
            return ProviderResponse(
                "APPROVE\nlooks good",
                tokens_used=15,
                done=True,
                input_tokens=10,
                output_tokens=5,
            )

    reviewer = DiffReviewer(ReviewProvider())
    decision = reviewer.review("Fix", "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-old\n+new\n", ())
    assert decision.approved is True
    assert decision.input_tokens == 10
    assert decision.output_tokens == 5
    assert decision.tokens_used == 15
    assert decision.cost_usd == 0.0
    assert decision.to_dict()["input_tokens"] == 10

    from agi_coding_agent.runtime import Pricing

    priced = DiffReviewer(
        ReviewProvider(),
        pricing=Pricing(input_per_million=1.0, output_per_million=2.0),
    )
    priced_decision = priced.review(
        "Fix", "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-old\n+new\n", ()
    )
    assert priced_decision.cost_usd == pytest.approx(0.00002)


def test_pipeline_validates_refs_before_running(tmp_path: Path) -> None:
    ws = _setup(tmp_path)
    with pytest.raises(ValueError):
        DraftFixPipeline(
            workspace=ws,
            provider=FixProvider(),
            policy=_policy(),
            checkpoints_dir=tmp_path / "cp",
            verify_commands=[VerifyCommand("calc", ("python", "-c", "pass"))],
            issue=IssueInput("example/repo", 1, "Fix add", "body"),
            head="../escape",
            sandbox_factory=LocalSandbox,
        )


def test_pipeline_prompt_redacts_issue_secrets(tmp_path: Path) -> None:
    ws = _setup(tmp_path)
    token = "ghp_" + "T" * 30

    class CaptureProvider:
        def __init__(self) -> None:
            self.prompt = ""

        def complete(self, task, context):
            del context
            self.prompt = task.prompt
            return ProviderResponse("done", tokens_used=1, done=True)

    provider = CaptureProvider()
    pipeline = DraftFixPipeline(
        workspace=ws,
        provider=provider,
        policy=_policy(),
        checkpoints_dir=tmp_path / "cp",
        verify_commands=[VerifyCommand("noop", ("python", "-c", "pass"))],
        issue=IssueInput("example/repo", 1, f"Fix {token}", f"api_key=sk-secret-value {token}"),
        head="agent/fix",
        sandbox_factory=LocalSandbox,
    )
    assert pipeline.run().status == "passed"
    assert token not in provider.prompt
    assert "sk-secret-value" not in provider.prompt
