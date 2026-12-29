"""Deterministic A/B experiments and approval-gated skill promotion."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .execution import ExecutionRunner, ExecutionTask, Solver
from .skills import SkillManifest
from .trajectory import SkillCandidate


class ExperimentError(ValueError):
    """Raised when an experiment request or result is invalid."""


@dataclass(frozen=True)
class ABResult:
    schema_version: int
    experiment_id: str
    baseline_id: str
    candidate_id: str
    total: int
    baseline_resolved: int
    candidate_resolved: int
    baseline_resolve_rate: float
    candidate_resolve_rate: float
    delta: float
    min_delta: float
    accepted: bool
    reason: str
    wins: int = 0
    losses: int = 0
    ties: int = 0
    p_value: float = 1.0
    significant: bool = False
    require_significance: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def mcnemar_exact_p(wins: int, losses: int) -> float:
    """Two-sided exact McNemar binomial p-value over discordant task pairs."""
    if (
        not isinstance(wins, int)
        or isinstance(wins, bool)
        or not isinstance(losses, int)
        or isinstance(losses, bool)
        or wins < 0
        or losses < 0
    ):
        raise ExperimentError("wins and losses must be non-negative integers")
    total = wins + losses
    if total == 0:
        return 1.0
    denominator = 2**total
    threshold = math.comb(total, wins)
    p_value = sum(
        math.comb(total, k)
        for k in range(total + 1)
        if math.comb(total, k) <= threshold
    ) / denominator
    return min(1.0, round(p_value, 12))


class ABRunner:
    """Compare baseline and candidate solvers on the same execution task suite."""

    def __init__(self, execution_runner: ExecutionRunner | None = None) -> None:
        self.execution_runner = execution_runner or ExecutionRunner()

    def run(
        self,
        tasks: tuple[ExecutionTask, ...],
        *,
        baseline_solver: Solver,
        candidate_solver: Solver,
        experiment_id: str,
        baseline_id: str,
        candidate_id: str,
        min_delta: float = 0.05,
        require_significance: bool = False,
        alpha: float = 0.05,
    ) -> ABResult:
        for name, value in (
            ("experiment_id", experiment_id),
            ("baseline_id", baseline_id),
            ("candidate_id", candidate_id),
        ):
            if not value or len(value) > 128 or any(ord(char) < 32 for char in value):
                raise ExperimentError(f"{name} must be a bounded non-empty identifier")
        if not 0.0 <= min_delta <= 1.0:
            raise ExperimentError("min_delta must be between zero and one")
        if not 0.0 < alpha < 1.0:
            raise ExperimentError("alpha must be between zero and one")
        if baseline_id == candidate_id:
            raise ExperimentError("baseline and candidate ids must differ")
        baseline = self.execution_runner.run(tasks, baseline_solver)
        candidate = self.execution_runner.run(tasks, candidate_solver)
        if baseline.total != candidate.total or baseline.resolve_rate is None or candidate.resolve_rate is None:
            raise ExperimentError("baseline and candidate must run the same non-empty suite")
        base_cases = {case.task_id: case.resolved for case in baseline.cases}
        cand_cases = {case.task_id: case.resolved for case in candidate.cases}
        wins = sum(
            1 for task_id, resolved in cand_cases.items() if resolved and not base_cases.get(task_id, False)
        )
        losses = sum(
            1 for task_id, resolved in base_cases.items() if resolved and not cand_cases.get(task_id, False)
        )
        ties = baseline.total - wins - losses
        p_value = mcnemar_exact_p(wins, losses)
        significant = p_value <= alpha
        delta = candidate.resolve_rate - baseline.resolve_rate
        accepted = (
            delta > 0.0
            and delta + 1e-12 >= min_delta
            and (not require_significance or significant)
        )
        if accepted:
            reason = "improved"
        elif delta < min_delta:
            reason = "insufficient_delta"
        elif require_significance and not significant:
            reason = "not_significant"
        else:
            reason = "no_improvement"
        return ABResult(
            schema_version=1,
            experiment_id=experiment_id,
            baseline_id=baseline_id,
            candidate_id=candidate_id,
            total=baseline.total,
            baseline_resolved=baseline.resolved,
            candidate_resolved=candidate.resolved,
            baseline_resolve_rate=baseline.resolve_rate,
            candidate_resolve_rate=candidate.resolve_rate,
            delta=delta,
            min_delta=min_delta,
            accepted=accepted,
            reason=reason,
            wins=wins,
            losses=losses,
            ties=ties,
            p_value=p_value,
            significant=significant,
            require_significance=require_significance,
        )

    @staticmethod
    def export(result: ABResult, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(result.to_dict(), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )


@dataclass(frozen=True)
class PromotionCandidate:
    skill: SkillCandidate
    experiment: ABResult


@dataclass(frozen=True)
class PromotionApproval:
    fingerprint: str
    operator: str


def promotion_fingerprint(candidate: PromotionCandidate) -> str:
    payload = {
        "candidate_id": candidate.skill.candidate_id,
        "failure_key": candidate.skill.failure_key,
        "support": candidate.skill.support,
        "summary": candidate.skill.summary,
        "suggested_permissions": list(candidate.skill.suggested_permissions),
        "evaluation_refs": list(candidate.skill.evaluation_refs),
        "experiment": candidate.experiment.to_dict(),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def promote_skill(
    candidate: PromotionCandidate,
    approval: PromotionApproval,
    path: Path,
) -> SkillManifest:
    """Write a declarative skill manifest only after an approved winning experiment."""
    if not candidate.experiment.accepted:
        raise PermissionError("experiment was not accepted; skill promotion is blocked")
    if not approval.operator.strip() or approval.fingerprint != promotion_fingerprint(candidate):
        raise PermissionError("approval does not match this exact promotion candidate")
    if path.exists():
        raise ValueError("skill manifest already exists")
    payload = {
        "skill_id": candidate.skill.candidate_id,
        "version": "0.1.0",
        "summary": candidate.skill.summary,
        "inputs": ["execution-suite"],
        "outputs": ["verified-skill-candidate"],
        "permissions": list(candidate.skill.suggested_permissions),
        "evaluation_refs": list(candidate.skill.evaluation_refs),
    }
    manifest = SkillManifest.from_dict(payload)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    except FileExistsError as exc:
        raise ValueError("skill manifest already exists") from exc
    return manifest
