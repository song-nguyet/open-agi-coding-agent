import subprocess
from pathlib import Path

import pytest

from agi_coding_agent.execution import ExecutionRunner, ExecutionTask, SolverMetrics, agent_solver
from agi_coding_agent.policy import Policy
from agi_coding_agent.provider import ProviderResponse
from agi_coding_agent.runtime import Pricing
from agi_coding_agent.sandbox import SandboxResult


class LocalSandbox:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace

    def run(self, argv: list[str]) -> SandboxResult:
        completed = subprocess.run(
            argv, cwd=self.workspace, capture_output=True, text=True, check=False
        )
        return SandboxResult(completed.returncode, completed.stdout + completed.stderr, False)


class CostProvider:
    def complete(self, task, context):
        del task, context
        return ProviderResponse(
            "done", tokens_used=5, done=True, input_tokens=2, output_tokens=3
        )


def _task(tmp_path: Path) -> tuple[ExecutionTask, ...]:
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    (fixture / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    return (
        ExecutionTask(
            "task",
            "Check add",
            fixture,
            (("python", "-c", "from calc import add; assert add(2, 3) == 5"),),
        ),
    )


def test_agent_solver_records_cost_in_execution_report(tmp_path: Path) -> None:
    solver = agent_solver(
        CostProvider(),
        policy=Policy(allow_write=True),
        pricing=Pricing(1.0, 2.0),
        max_cost_usd=1.0,
        max_context_chars=500,
    )
    report = ExecutionRunner(LocalSandbox).run(_task(tmp_path), solver)
    assert report.resolved == 1
    assert report.cases[0].cost_usd == pytest.approx(0.000008)
    assert report.cost_usd == pytest.approx(0.000008)
    assert report.to_dict()["cost_usd"] == pytest.approx(0.000008)


def test_agent_solver_cost_budget_failure_is_recorded(tmp_path: Path) -> None:
    solver = agent_solver(
        CostProvider(),
        policy=Policy(allow_write=True),
        pricing=Pricing(1.0, 2.0),
        max_cost_usd=0.000001,
    )
    report = ExecutionRunner(LocalSandbox).run(_task(tmp_path), solver)
    assert report.resolved == 0
    assert report.cases[0].failure_code == "AgentRunError"
    assert report.cost_usd == 0.0


def test_solver_metrics_validates_cost() -> None:
    assert SolverMetrics(cost_usd=0.5).cost_usd == 0.5
    with pytest.raises(ValueError):
        SolverMetrics(cost_usd=-1.0)
    with pytest.raises(ValueError):
        SolverMetrics(cost_usd=float("nan"))
