import subprocess
from pathlib import Path

from agi_coding_agent.execution import ExecutionRunner, load_execution_tasks
from agi_coding_agent.sandbox import SandboxResult

SUITE = Path(__file__).resolve().parents[1] / "evals" / "execution"


class LocalSandbox:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace

    def run(self, argv: list[str]) -> SandboxResult:
        completed = subprocess.run(
            argv, cwd=self.workspace, capture_output=True, text=True, check=False
        )
        return SandboxResult(completed.returncode, completed.stdout + completed.stderr, False)


REFERENCE_FIXES = {
    "example-fix-add": (
        "calc.py",
        "def add(a, b):\n    return a + b\n",
    ),
    "example-fix-parse-positive": (
        "parse.py",
        (
            "def parse_positive(value: str) -> int:\n"
            "    number = int(value.strip())\n"
            "    if number <= 0:\n"
            "        raise ValueError('value must be positive')\n"
            "    return number\n"
        ),
    ),
    "example-fix-rotate": (
        "listutil.py",
        (
            "def rotate(values, n):\n"
            "    if not values:\n"
            "        return []\n"
            "    shift = n % len(values)\n"
            "    return values[-shift:] + values[:-shift] if shift else list(values)\n"
        ),
    ),
    "example-fix-slugify": (
        "slug.py",
        (
            "import re\n\n"
            "def slugify(value: str) -> str:\n"
            "    return re.sub(r'[^a-z0-9]+', '-', value.lower()).strip('-')\n"
        ),
    ),
}


def test_execution_suite_loads_all_synthetic_tasks() -> None:
    tasks = load_execution_tasks(SUITE)
    assert sorted(task.task_id for task in tasks) == [
        "example-fix-add",
        "example-fix-parse-positive",
        "example-fix-rotate",
        "example-fix-slugify",
    ]
    with_baselines = sorted(task.task_id for task in tasks if task.baseline_tests)
    assert with_baselines == [
        "example-fix-parse-positive",
        "example-fix-rotate",
        "example-fix-slugify",
    ]
    assert all(task.hidden_tests for task in tasks)


def test_execution_suite_all_tasks_resolve_with_reference_fixes() -> None:
    tasks = load_execution_tasks(SUITE)

    def solver(task, workspace: Path) -> None:
        filename, content = REFERENCE_FIXES[task.task_id]
        (workspace / filename).write_text(content, encoding="utf-8")

    report = ExecutionRunner(LocalSandbox).run(tasks, solver)
    assert report.total == 4
    assert report.resolved == 4
    assert report.resolve_rate == 1.0
    assert report.regressions == 0
    assert report.regression_rate == 0.0
    assert all(case.failure_code is None for case in report.cases)
