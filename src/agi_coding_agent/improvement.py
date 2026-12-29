"""Approval-gated orchestration from trajectories to failure mining, A/B, promotion."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from .execution import ExecutionTask, Solver
from .self_improve import (
    ABResult,
    ABRunner,
    PromotionApproval,
    PromotionCandidate,
    promote_skill,
    promotion_fingerprint,
)
from .trajectory import (
    FailureMiningReport,
    TrajectoryStore,
    mine_failures,
)

CycleStatus = Literal["no_candidate", "rejected", "awaiting_approval", "promoted"]


@dataclass(frozen=True)
class ImprovementCycleResult:
    schema_version: int
    status: CycleStatus
    reason: str
    mining: FailureMiningReport
    experiment: ABResult | None
    candidate: PromotionCandidate | None
    fingerprint: str | None
    promoted_path: str | None

    def to_dict(self) -> dict[str, Any]:
        candidate_payload: dict[str, Any] | None = None
        if self.candidate is not None:
            candidate_payload = {
                "skill": self.candidate.skill.to_dict(),
                "fingerprint": self.fingerprint,
            }
        return {
            "schema_version": self.schema_version,
            "status": self.status,
            "reason": self.reason,
            "mining": self.mining.to_dict(),
            "experiment": self.experiment.to_dict() if self.experiment is not None else None,
            "candidate": candidate_payload,
            "fingerprint": self.fingerprint,
            "promoted_path": self.promoted_path,
        }

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )


class ImprovementCycle:
    """Mine failures, run one A/B experiment, and promote only with operator approval."""

    def __init__(
        self,
        trajectory_store: TrajectoryStore,
        tasks: tuple[ExecutionTask, ...],
        *,
        min_support: int = 2,
        max_candidates: int = 1,
        runner: ABRunner | None = None,
    ) -> None:
        if min_support < 1 or max_candidates < 1:
            raise ValueError("min_support and max_candidates must be positive")
        self.trajectory_store = trajectory_store
        self.tasks = tasks
        self.min_support = min_support
        self.max_candidates = max_candidates
        self.runner = runner or ABRunner()

    def run(
        self,
        *,
        baseline_solver: Solver,
        candidate_solver: Solver,
        baseline_id: str,
        candidate_id: str,
        experiment_id: str,
        min_delta: float = 0.05,
        require_significance: bool = False,
        alpha: float = 0.05,
        approval: PromotionApproval | None = None,
        skills_dir: Path | None = None,
    ) -> ImprovementCycleResult:
        mining = mine_failures(
            self.trajectory_store.records(),
            min_support=self.min_support,
        )
        candidates = mining.candidates[: self.max_candidates]
        if not candidates:
            return ImprovementCycleResult(
                1,
                "no_candidate",
                "no_failure_cluster_met_support",
                mining,
                None,
                None,
                None,
                None,
            )
        skill = candidates[0]
        experiment = self.runner.run(
            self.tasks,
            baseline_solver=baseline_solver,
            candidate_solver=candidate_solver,
            experiment_id=experiment_id,
            baseline_id=baseline_id,
            candidate_id=candidate_id,
            min_delta=min_delta,
            require_significance=require_significance,
            alpha=alpha,
        )
        candidate = PromotionCandidate(skill, experiment)
        fingerprint = promotion_fingerprint(candidate)
        if not experiment.accepted:
            return ImprovementCycleResult(
                1,
                "rejected",
                experiment.reason,
                mining,
                experiment,
                candidate,
                fingerprint,
                None,
            )
        if approval is None:
            return ImprovementCycleResult(
                1,
                "awaiting_approval",
                "approval_required",
                mining,
                experiment,
                candidate,
                fingerprint,
                None,
            )
        if not approval.operator.strip() or approval.fingerprint != fingerprint:
            return ImprovementCycleResult(
                1,
                "awaiting_approval",
                "approval_mismatch",
                mining,
                experiment,
                candidate,
                fingerprint,
                None,
            )
        if skills_dir is None:
            return ImprovementCycleResult(
                1,
                "awaiting_approval",
                "skills_dir_required",
                mining,
                experiment,
                candidate,
                fingerprint,
                None,
            )
        target = skills_dir / f"{skill.candidate_id}.json"
        promote_skill(candidate, approval, target)
        return ImprovementCycleResult(
            1,
            "promoted",
            "promoted",
            mining,
            experiment,
            candidate,
            fingerprint,
            str(target),
        )
