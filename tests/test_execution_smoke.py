import json
import subprocess
import sys
from pathlib import Path

from agi_coding_agent.sandbox import SandboxResult


class LocalSandbox:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace

    def run(self, argv: list[str]) -> SandboxResult:
        completed = subprocess.run(
            argv, cwd=self.workspace, capture_output=True, text=True, check=False
        )
        return SandboxResult(completed.returncode, completed.stdout + completed.stderr, False)


def test_execution_smoke_suite_resolves_all_examples() -> None:
    from scripts.run_execution_smoke import run_suite

    suite = Path(__file__).resolve().parents[1] / "evals" / "execution"
    report = run_suite(suite, LocalSandbox)
    assert report.total >= 4
    assert report.failed == 0
    assert report.resolved == report.total
    assert report.regressions == 0
    assert report.cost_usd == 0.0


def test_execution_smoke_respects_fail_flag(tmp_path: Path, monkeypatch) -> None:
    from scripts import run_execution_smoke

    report = run_execution_smoke.ExecutionReport(
        1, "execution", 1, 0, 1, 0.0, (), regressions=0
    )
    monkeypatch.setattr(run_execution_smoke, "run_suite", lambda suite: report)
    monkeypatch.setattr(
        run_execution_smoke.ExecutionRunner,
        "export",
        staticmethod(lambda rep, path: path.write_text("{}", encoding="utf-8")),
    )
    output = tmp_path / "report.json"
    monkeypatch.setattr(
        sys,
        "argv",
        ["run_execution_smoke.py", "--output", str(output), "--fail-on-failure"],
    )
    assert run_execution_smoke.main() == 1
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload == {}


def test_execution_smoke_cli_success(tmp_path: Path, monkeypatch, capsys) -> None:
    from scripts import run_execution_smoke

    output = tmp_path / "report.json"
    monkeypatch.setattr(
        run_execution_smoke,
        "run_suite",
        lambda suite: run_execution_smoke.ExecutionReport(
            1, "execution", 1, 1, 0, 1.0, (), regressions=0
        ),
    )
    monkeypatch.setattr(
        run_execution_smoke.ExecutionRunner,
        "export",
        staticmethod(lambda rep, path: path.write_text("{\"ok\": true}", encoding="utf-8")),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["run_execution_smoke.py", "--output", str(output), "--fail-on-failure"],
    )
    assert run_execution_smoke.main() == 0
    assert json.loads(capsys.readouterr().out)["resolved"] == 1
