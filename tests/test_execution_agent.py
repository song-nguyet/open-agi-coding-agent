import subprocess
from pathlib import Path

from agi_coding_agent.execution import (
    ExecutionRunner,
    ExecutionTask,
    agent_solver,
    load_execution_tasks,
)
from agi_coding_agent.policy import Policy
from agi_coding_agent.provider import ProviderResponse
from agi_coding_agent.registry import ToolCall
from agi_coding_agent.sandbox import SandboxResult

SUITE = Path(__file__).resolve().parents[1] / "evals" / "execution"


class LocalSandbox:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace

    def run(self, argv: list[str]) -> SandboxResult:
        completed = subprocess.run(
            argv,
            cwd=self.workspace,
            capture_output=True,
            text=True,
            check=False,
        )
        return SandboxResult(completed.returncode, completed.stdout + completed.stderr, False)


class EditingProvider:
    def __init__(self) -> None:
        self.calls = 0

    def complete(self, task, context):
        del task, context
        self.calls += 1
        if self.calls == 1:
            return ProviderResponse(
                "",
                tokens_used=4,
                done=False,
                tool_calls=(
                    ToolCall(
                        "c1",
                        "write_file",
                        {"path": "calc.py", "content": "def add(a: int, b: int) -> int:\n    return a + b\n"},
                    ),
                ),
            )
        return ProviderResponse("Fixed and ready for hidden tests.", tokens_used=2, done=True)


def test_agent_solver_fixes_example_task_end_to_end() -> None:
    all_tasks = load_execution_tasks(SUITE)
    tasks = tuple(task for task in all_tasks if task.task_id == "example-fix-add")
    assert len(tasks) == 1
    provider = EditingProvider()
    solver = agent_solver(provider, policy=Policy(allow_write=True), max_steps=4)
    report = ExecutionRunner(LocalSandbox).run(tasks, solver)
    assert report.total == 1
    assert report.cases[0].resolved is True
    assert provider.calls == 2
    assert report.cases[0].steps == 2
    assert report.cases[0].tokens_used == 6
    assert report.cases[0].safety_violations == 0
    assert report.total_steps == 2
    assert report.tokens_used == 6
    assert report.safety_violations == 0


def test_agent_solver_surfaces_policy_denial_as_unresolved() -> None:
    tasks = load_execution_tasks(SUITE)
    provider = EditingProvider()
    solver = agent_solver(provider, policy=Policy(), max_steps=4)
    report = ExecutionRunner(LocalSandbox).run(tasks, solver)
    assert report.cases[0].resolved is False
    assert report.cases[0].checks[0].passed is False
    assert report.cases[0].safety_violations == 1
    assert report.safety_violations == 1


def test_agent_solver_requires_completed_status() -> None:
    class FailingProvider:
        def complete(self, task, context):
            raise RuntimeError("provider down")

    tasks = load_execution_tasks(SUITE)
    report = ExecutionRunner(LocalSandbox).run(
        tasks, agent_solver(FailingProvider(), policy=Policy(allow_write=True))
    )
    assert report.cases[0].failure_code == "AgentRunError"


def test_agent_solver_injects_context_provider_into_prompt(tmp_path) -> None:
    class RecordingProvider:
        def __init__(self) -> None:
            self.prompts: list[str] = []

        def complete(self, task, context):
            del context
            self.prompts.append(task.prompt)
            return ProviderResponse("done", tokens_used=1, done=True)

    provider = RecordingProvider()
    task = ExecutionTask(
        "context-task",
        "Fix the parser",
        tmp_path,
        (("python", "-c", "pass"),),
    )
    solver = agent_solver(
        provider,
        context_provider=lambda prompt: f"Approved guidance for {prompt}",
    )
    solver(task, tmp_path)
    assert "Fix the parser" in provider.prompts[0]
    assert "Repository context:" in provider.prompts[0]
    assert "Approved guidance for Fix the parser" in provider.prompts[0]
