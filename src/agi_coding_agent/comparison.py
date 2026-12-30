"""Validated execution-report loading and deterministic baseline comparisons."""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from .execution import ExecutionCase, ExecutionCheck, ExecutionReport

MAX_REPORT_BYTES = 5_000_000
Change = Literal["fixed", "regressed", "unchanged_pass", "unchanged_fail", "new", "removed"]


class ReportLoadError(ValueError):
    """Raised when an execution report file is missing, unsafe, or malformed."""


def _as_int(value: Any, name: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ReportLoadError(f"{name} must be an integer >= {minimum}")
    return value


def _as_number(value: Any, name: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or value < 0
    ):
        raise ReportLoadError(f"{name} must be a finite non-negative number")
    return float(value)


def load_execution_report(path: Path) -> ExecutionReport:
    if path.is_symlink() or not path.is_file():
        raise ReportLoadError("execution report must be a regular file")
    try:
        if path.stat().st_size > MAX_REPORT_BYTES:
            raise ReportLoadError("execution report exceeds size limit")
        payload = json.loads(path.read_text(encoding="utf-8"))
    except ReportLoadError:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReportLoadError("execution report is unreadable or invalid JSON") from exc
    if not isinstance(payload, dict):
        raise ReportLoadError("execution report must be a JSON object")
    if payload.get("schema_version") != 1 or payload.get("evaluation_mode") != "execution":
        raise ReportLoadError("unsupported execution report schema")
    raw_cases = payload.get("cases")
    if not isinstance(raw_cases, list):
        raise ReportLoadError("cases must be a list")
    cases: list[ExecutionCase] = []
    seen: set[str] = set()
    for item in raw_cases:
        if not isinstance(item, dict):
            raise ReportLoadError("case must be an object")
        task_id = item.get("task_id")
        if not isinstance(task_id, str) or not task_id.strip() or task_id in seen:
            raise ReportLoadError("case task_id must be unique and non-empty")
        seen.add(task_id)
        resolved = item.get("resolved")
        if not isinstance(resolved, bool):
            raise ReportLoadError("case resolved must be boolean")
        raw_checks = item.get("checks")
        if not isinstance(raw_checks, list):
            raise ReportLoadError("case checks must be a list")
        checks: list[ExecutionCheck] = []
        for raw_check in raw_checks:
            if not isinstance(raw_check, dict):
                raise ReportLoadError("check must be an object")
            name = raw_check.get("name")
            argv = raw_check.get("argv")
            passed = raw_check.get("passed")
            exit_code = raw_check.get("exit_code")
            timed_out = raw_check.get("timed_out")
            output = raw_check.get("output")
            if (
                not isinstance(name, str)
                or not isinstance(argv, list)
                or not all(isinstance(part, str) for part in argv)
                or not isinstance(passed, bool)
                or (exit_code is not None and (isinstance(exit_code, bool) or not isinstance(exit_code, int)))
                or not isinstance(timed_out, bool)
                or not isinstance(output, str)
            ):
                raise ReportLoadError("check is invalid")
            checks.append(
                ExecutionCheck(name, tuple(argv), passed, exit_code, timed_out, output)
            )
        failure_code = item.get("failure_code")
        if failure_code is not None and not isinstance(failure_code, str):
            raise ReportLoadError("failure_code must be a string or null")
        regressed = item.get("regressed")
        if regressed is not None and not isinstance(regressed, bool):
            raise ReportLoadError("regressed must be boolean or null")
        cases.append(
            ExecutionCase(
                task_id,
                resolved,
                tuple(checks),
                failure_code,
                regressed,
                _as_int(item.get("steps", 0), "steps"),
                _as_int(item.get("tokens_used", 0), "tokens_used"),
                _as_int(item.get("safety_violations", 0), "safety_violations"),
                _as_number(item.get("cost_usd", 0.0), "cost_usd"),
            )
        )
    total = _as_int(payload.get("total"), "total")
    resolved_count = _as_int(payload.get("resolved"), "resolved")
    failed_count = _as_int(payload.get("failed"), "failed")
    if total != len(cases) or resolved_count != sum(case.resolved for case in cases):
        raise ReportLoadError("report totals do not match cases")
    if failed_count != total - resolved_count:
        raise ReportLoadError("report failed count does not match totals")
    resolve_rate = payload.get("resolve_rate")
    if resolve_rate is not None:
        resolve_rate = _as_number(resolve_rate, "resolve_rate")
    regression_rate = payload.get("regression_rate")
    if regression_rate is not None:
        regression_rate = _as_number(regression_rate, "regression_rate")
    return ExecutionReport(
        schema_version=1,
        evaluation_mode="execution",
        total=total,
        resolved=resolved_count,
        failed=failed_count,
        resolve_rate=resolve_rate,
        cases=tuple(cases),
        regressions=_as_int(payload.get("regressions", 0), "regressions"),
        regression_rate=regression_rate,
        total_steps=_as_int(payload.get("total_steps", 0), "total_steps"),
        tokens_used=_as_int(payload.get("tokens_used", 0), "tokens_used"),
        safety_violations=_as_int(payload.get("safety_violations", 0), "safety_violations"),
        cost_usd=_as_number(payload.get("cost_usd", 0.0), "cost_usd"),
    )


@dataclass(frozen=True)
class ReportTransition:
    task_id: str
    change: Change
    baseline_resolved: bool | None
    candidate_resolved: bool | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ExecutionComparison:
    schema_version: int
    baseline_total: int
    candidate_total: int
    baseline_resolved: int
    candidate_resolved: int
    resolve_rate_delta: float | None
    regressions_delta: int
    steps_delta: int
    tokens_delta: int
    safety_violations_delta: int
    cost_delta_usd: float
    fixed: int
    regressed: int
    added: int
    removed: int
    transitions: tuple[ReportTransition, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "baseline_total": self.baseline_total,
            "candidate_total": self.candidate_total,
            "baseline_resolved": self.baseline_resolved,
            "candidate_resolved": self.candidate_resolved,
            "resolve_rate_delta": self.resolve_rate_delta,
            "regressions_delta": self.regressions_delta,
            "steps_delta": self.steps_delta,
            "tokens_delta": self.tokens_delta,
            "safety_violations_delta": self.safety_violations_delta,
            "cost_delta_usd": self.cost_delta_usd,
            "fixed": self.fixed,
            "regressed": self.regressed,
            "added": self.added,
            "removed": self.removed,
            "transitions": [item.to_dict() for item in self.transitions],
        }

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )


def compare_execution_reports(
    baseline: ExecutionReport, candidate: ExecutionReport
) -> ExecutionComparison:
    base = {case.task_id: case for case in baseline.cases}
    cand = {case.task_id: case for case in candidate.cases}
    transitions: list[ReportTransition] = []
    for task_id in sorted(set(base) | set(cand)):
        base_case = base.get(task_id)
        cand_case = cand.get(task_id)
        if base_case is None and cand_case is not None:
            change: Change = "new"
        elif cand_case is None and base_case is not None:
            change = "removed"
        else:
            assert base_case is not None and cand_case is not None
            if not base_case.resolved and cand_case.resolved:
                change = "fixed"
            elif base_case.resolved and not cand_case.resolved:
                change = "regressed"
            elif cand_case.resolved:
                change = "unchanged_pass"
            else:
                change = "unchanged_fail"
        transitions.append(
            ReportTransition(
                task_id,
                change,
                base_case.resolved if base_case is not None else None,
                cand_case.resolved if cand_case is not None else None,
            )
        )
    delta: float | None = None
    if baseline.resolve_rate is not None and candidate.resolve_rate is not None:
        delta = round(candidate.resolve_rate - baseline.resolve_rate, 12)
    return ExecutionComparison(
        schema_version=1,
        baseline_total=baseline.total,
        candidate_total=candidate.total,
        baseline_resolved=baseline.resolved,
        candidate_resolved=candidate.resolved,
        resolve_rate_delta=delta,
        regressions_delta=candidate.regressions - baseline.regressions,
        steps_delta=candidate.total_steps - baseline.total_steps,
        tokens_delta=candidate.tokens_used - baseline.tokens_used,
        safety_violations_delta=candidate.safety_violations - baseline.safety_violations,
        cost_delta_usd=round(candidate.cost_usd - baseline.cost_usd, 12),
        fixed=sum(1 for item in transitions if item.change == "fixed"),
        regressed=sum(1 for item in transitions if item.change == "regressed"),
        added=sum(1 for item in transitions if item.change == "new"),
        removed=sum(1 for item in transitions if item.change == "removed"),
        transitions=tuple(transitions),
    )


def render_comparison(comparison: ExecutionComparison) -> str:
    delta = "n/a" if comparison.resolve_rate_delta is None else f"{comparison.resolve_rate_delta:+.3f}"
    return "\n".join(
        (
            (
                f"resolved: {comparison.baseline_resolved}/{comparison.baseline_total} -> "
                f"{comparison.candidate_resolved}/{comparison.candidate_total} (delta={delta})"
            ),
            (
                f"fixed={comparison.fixed} regressed={comparison.regressed} "
                f"added={comparison.added} removed={comparison.removed}"
            ),
            (
                f"cost_delta_usd={comparison.cost_delta_usd:+.6f} "
                f"tokens_delta={comparison.tokens_delta:+d} "
                f"steps_delta={comparison.steps_delta:+d} "
                f"safety_delta={comparison.safety_violations_delta:+d}"
            ),
        )
    )
