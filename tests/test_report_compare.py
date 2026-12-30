import json
from pathlib import Path

import pytest

from agi_coding_agent.comparison import (
    ExecutionComparison,
    ReportLoadError,
    compare_execution_reports,
    load_execution_report,
    render_comparison,
)
from agi_coding_agent.execution import (
    ExecutionCase,
    ExecutionCheck,
    ExecutionReport,
    ExecutionRunner,
)


def _check(name: str = "hidden-1", passed: bool = True) -> ExecutionCheck:
    return ExecutionCheck(name, ("python", "-c", "pass"), passed, 0 if passed else 1, False, "ok")


def _case(task_id: str, resolved: bool, **kwargs) -> ExecutionCase:
    return ExecutionCase(
        task_id,
        resolved,
        (_check(passed=resolved),),
        kwargs.get("failure_code"),
        kwargs.get("regressed", False),
        kwargs.get("steps", 2),
        kwargs.get("tokens_used", 10),
        kwargs.get("safety_violations", 0),
        kwargs.get("cost_usd", 0.001),
    )


def _report(cases: tuple[ExecutionCase, ...]) -> ExecutionReport:
    resolved = sum(case.resolved for case in cases)
    return ExecutionReport(
        schema_version=1,
        evaluation_mode="execution",
        total=len(cases),
        resolved=resolved,
        failed=len(cases) - resolved,
        resolve_rate=resolved / len(cases) if cases else None,
        cases=cases,
        regressions=sum(1 for case in cases if case.regressed),
        regression_rate=None,
        total_steps=sum(case.steps for case in cases),
        tokens_used=sum(case.tokens_used for case in cases),
        safety_violations=sum(case.safety_violations for case in cases),
        cost_usd=sum(case.cost_usd for case in cases),
    )


def test_compare_execution_reports_tracks_transitions_and_deltas() -> None:
    baseline = _report(
        (
            _case("fixed", False),
            _case("regressed", True),
            _case("same-pass", True),
            _case("same-fail", False),
            _case("removed", True),
        )
    )
    candidate = _report(
        (
            _case("fixed", True),
            _case("regressed", False, failure_code="AssertionError"),
            _case("same-pass", True),
            _case("same-fail", False),
            _case("new", True),
        )
    )
    comparison = compare_execution_reports(baseline, candidate)
    assert isinstance(comparison, ExecutionComparison)
    assert comparison.resolve_rate_delta == pytest.approx(0.0)
    assert comparison.cost_delta_usd == pytest.approx(0.0)
    assert comparison.tokens_delta == 0
    assert comparison.steps_delta == 0
    changes = {item.task_id: item.change for item in comparison.transitions}
    assert changes == {
        "fixed": "fixed",
        "regressed": "regressed",
        "same-pass": "unchanged_pass",
        "same-fail": "unchanged_fail",
        "removed": "removed",
        "new": "new",
    }
    assert comparison.fixed == 1
    assert comparison.regressed == 1
    assert comparison.added == 1
    assert comparison.removed == 1
    payload = comparison.to_dict()
    assert payload["schema_version"] == 1
    assert payload["resolve_rate_delta"] == 0.0
    text = render_comparison(comparison)
    assert "fixed=1" in text
    assert "regressed=1" in text


def test_report_load_roundtrip_with_runner_export(tmp_path: Path) -> None:
    report = _report((_case("t1", True), _case("t2", False, failure_code="TimeoutError")))
    path = tmp_path / "execution.json"
    ExecutionRunner.export(report, path)
    loaded = load_execution_report(path)
    assert loaded == report


def test_report_loader_rejects_invalid_or_corrupt_files(tmp_path: Path) -> None:
    with pytest.raises(ReportLoadError):
        load_execution_report(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("not json", encoding="utf-8")
    with pytest.raises(ReportLoadError):
        load_execution_report(bad)
    bad.write_text(json.dumps({"schema_version": 99}), encoding="utf-8")
    with pytest.raises(ReportLoadError):
        load_execution_report(bad)
    duplicate = {
        "schema_version": 1,
        "evaluation_mode": "execution",
        "total": 2,
        "resolved": 2,
        "failed": 0,
        "resolve_rate": 1.0,
        "cases": [
            {"task_id": "a", "resolved": True, "checks": []},
            {"task_id": "a", "resolved": True, "checks": []},
        ],
    }
    bad.write_text(json.dumps(duplicate), encoding="utf-8")
    with pytest.raises(ReportLoadError):
        load_execution_report(bad)
    target = tmp_path / "real.json"
    target.write_text("{}", encoding="utf-8")
    link = tmp_path / "link.json"
    link.symlink_to(target)
    with pytest.raises(ReportLoadError):
        load_execution_report(link)


def test_comparison_cli_json_and_text(tmp_path, capsys) -> None:
    from agi_coding_agent.cli import main

    baseline = _report((_case("a", False),))
    candidate = _report((_case("a", True),))
    base_path = tmp_path / "base.json"
    cand_path = tmp_path / "cand.json"
    ExecutionRunner.export(baseline, base_path)
    ExecutionRunner.export(candidate, cand_path)
    assert main(["compare-reports", str(base_path), str(cand_path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["resolve_rate_delta"] == 1.0
    assert payload["fixed"] == 1
    assert main(["compare-reports", str(base_path), str(cand_path)]) == 0
    assert "fixed=1" in capsys.readouterr().out
    assert main(["compare-reports", str(base_path), str(tmp_path / "missing.json")]) == 2
    assert "error:" in capsys.readouterr().err
