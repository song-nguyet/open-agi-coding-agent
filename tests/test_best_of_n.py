import json
import subprocess
from pathlib import Path

import pytest

from agi_coding_agent.best_of_n import BestOfNError, BestOfNResult, BestOfNRunner, SampleOutcome
from agi_coding_agent.policy import Policy, PolicyViolation
from agi_coding_agent.provider import ProviderResponse
from agi_coding_agent.registry import ToolCall
from agi_coding_agent.runtime import Pricing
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


class SampleProvider:
    def __init__(self, fix_on_sample: int | None) -> None:
        self.fix_on_sample = fix_on_sample
        self.step = 0

    def complete(self, task, context):
        del context
        self.step += 1
        if self.step % 2 == 1:
            sample = 2 if "sample 2" in task.prompt.lower() else 1
            body = "a + b" if sample == self.fix_on_sample else "a * b"
            return ProviderResponse(
                "",
                tokens_used=1,
                done=False,
                tool_calls=(
                    ToolCall(
                        f"c{self.step}",
                        "write_file",
                        {"path": "calc.py", "content": f"def add(a, b):\n    return {body}\n"},
                    ),
                ),
            )
        return ProviderResponse("done", tokens_used=1, done=True)


def _setup(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "calc.py").write_text("def add(a, b):\n    return 0\n", encoding="utf-8")
    return ws


def _policy() -> Policy:
    return Policy(allow_write=True, allow_shell=True, allowed_commands=("python",))


def _verify() -> list[VerifyCommand]:
    return [
        VerifyCommand(
            "calc",
            ("python", "-c", "from calc import add; assert add(2, 3) == 5"),
        )
    ]


def _runner(tmp_path: Path, ws: Path, provider, samples: int = 2) -> BestOfNRunner:
    return BestOfNRunner(
        workspace=ws,
        provider=provider,
        policy=_policy(),
        checkpoints_dir=tmp_path / "cp",
        verify_commands=_verify(),
        samples=samples,
        sandbox_factory=LocalSandbox,
    )


def test_best_of_n_selects_first_passing_sample(tmp_path: Path) -> None:
    ws = _setup(tmp_path)
    result = _runner(tmp_path, ws, SampleProvider(fix_on_sample=2)).run("Fix calc")
    assert isinstance(result, BestOfNResult)
    assert result.status == "passed"
    assert result.total_samples == 2
    assert result.selected_sample == 2
    assert result.restored is False
    assert [sample.sample_index for sample in result.samples] == [1, 2]
    assert [sample.passed for sample in result.samples] == [False, True]
    assert isinstance(result.samples[0], SampleOutcome)
    assert (ws / "calc.py").read_text(encoding="utf-8") == "def add(a, b):\n    return a + b\n"


def test_best_of_n_restores_after_all_samples_fail(tmp_path: Path) -> None:
    ws = _setup(tmp_path)
    result = _runner(tmp_path, ws, SampleProvider(fix_on_sample=None), samples=2).run("Fix calc")
    assert result.status == "failed"
    assert result.selected_sample is None
    assert result.restored is True
    assert len(result.samples) == 2
    assert all(not sample.passed for sample in result.samples)
    assert (ws / "calc.py").read_text(encoding="utf-8") == "def add(a, b):\n    return 0\n"


def test_best_of_n_validation_and_policy_gate(tmp_path: Path) -> None:
    ws = _setup(tmp_path)
    with pytest.raises(BestOfNError):
        _runner(tmp_path, ws, SampleProvider(None), samples=0)
    with pytest.raises(BestOfNError):
        BestOfNRunner(
            workspace=ws,
            provider=SampleProvider(None),
            policy=_policy(),
            checkpoints_dir=tmp_path / "cp",
            verify_commands=[],
            sandbox_factory=LocalSandbox,
        )
    with pytest.raises(PolicyViolation):
        BestOfNRunner(
            workspace=ws,
            provider=SampleProvider(None),
            policy=Policy(allow_write=True),
            checkpoints_dir=tmp_path / "cp",
            verify_commands=_verify(),
            sandbox_factory=LocalSandbox,
        ).run("Fix calc")
    with pytest.raises(BestOfNError):
        _runner(tmp_path, ws, SampleProvider(None)).run("   ")


def test_best_of_n_passes_extended_tools_flag(tmp_path: Path) -> None:
    ws = _setup(tmp_path)

    class ToolProvider:
        def __init__(self) -> None:
            self.tools: tuple[object, ...] = ()

        def complete(self, task, context):
            del task, context
            return ProviderResponse("done", tokens_used=1, done=True)

    provider = ToolProvider()
    runner = BestOfNRunner(
        workspace=ws,
        provider=provider,
        policy=_policy(),
        checkpoints_dir=tmp_path / "cp",
        verify_commands=[VerifyCommand("noop", ("python", "-c", "pass"))],
        samples=1,
        sandbox_factory=LocalSandbox,
        extended_tools=False,
    )
    assert runner.run("Do work").status == "passed"
    names = {spec.name for spec in provider.tools}  # type: ignore[attr-defined]
    assert "write_file" in names
    assert "apply_patch" not in names


def test_best_of_n_export_is_deterministic(tmp_path: Path) -> None:
    ws = _setup(tmp_path)
    result = _runner(tmp_path, ws, SampleProvider(fix_on_sample=1)).run("Fix calc")
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    result.write(a)
    result.write(b)
    assert a.read_bytes() == b.read_bytes()
    payload = json.loads(a.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["status"] == "passed"
    assert payload["selected_sample"] == 1
    assert payload["samples"][0]["passed"] is True


def test_best_of_n_reports_aggregate_metrics(tmp_path: Path) -> None:
    ws = _setup(tmp_path)
    result = _runner(tmp_path, ws, SampleProvider(fix_on_sample=None), samples=2).run("Fix calc")
    assert result.steps == 4
    assert result.tokens_used == 4
    assert result.cost_usd == 0.0
    assert result.samples[0].steps == 2
    assert result.samples[0].tokens_used == 2
    payload = result.to_dict()
    assert payload["tokens_used"] == 4
    assert payload["samples"][1]["steps"] == 2


@pytest.mark.parametrize(("budget", "expected_samples"), [(1.0, 1), (1.5, 2)])
def test_best_of_n_stops_starting_samples_at_cumulative_budget(
    tmp_path: Path, budget: float, expected_samples: int
) -> None:
    class PricedProvider:
        calls = 0

        def complete(self, task, context):
            self.calls += 1
            return ProviderResponse("done", tokens_used=2, input_tokens=1, output_tokens=1)

    ws = _setup(tmp_path)
    provider = PricedProvider()
    runner = BestOfNRunner(
        workspace=ws,
        provider=provider,
        policy=_policy(),
        checkpoints_dir=tmp_path / "cp",
        verify_commands=_verify(),
        samples=3,
        sandbox_factory=LocalSandbox,
        pricing=Pricing(500_000, 500_000),
        max_total_cost_usd=budget,
    )
    for _ in range(2):
        result = runner.run("Fix calc")
        assert result.status == "failed"
        assert result.restored
        assert result.total_samples == 3
        assert len(result.samples) == expected_samples
        assert result.cost_usd == expected_samples
    assert provider.calls == 2 * expected_samples
