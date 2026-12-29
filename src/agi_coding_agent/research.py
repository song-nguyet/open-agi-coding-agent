"""Deterministic offline experiment routing and privacy-minimized reports."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .evaluation import EvaluationTask


@dataclass(frozen=True)
class Strategy:
    strategy_id: str
    description: str
    run: Callable[[EvaluationTask], str]


@dataclass(frozen=True)
class ExperimentResult:
    experiment_id: str
    strategy_id: str
    task_id: str
    output_sha256: str
    output_chars: int
    accepted: bool


class ExperimentRunner:
    def __init__(self, strategies: tuple[Strategy, ...], max_strategies: int = 32) -> None:
        if max_strategies < 1 or len(strategies) > max_strategies:
            raise ValueError("strategy count exceeds configured limit")
        self.strategies = {strategy.strategy_id: strategy for strategy in strategies}
        if len(self.strategies) != len(strategies) or any(not key for key in self.strategies):
            raise ValueError("strategy ids must be unique and non-empty")

    def run(self, experiment_id: str, strategy_id: str, task: EvaluationTask) -> ExperimentResult:
        if strategy_id not in self.strategies:
            raise ValueError("unknown experiment strategy")
        output = self.strategies[strategy_id].run(task)
        if not isinstance(output, str):
            raise TypeError("strategy output must be text")
        bounded = output[:16_000]
        return ExperimentResult(
            experiment_id,
            strategy_id,
            task.task_id,
            hashlib.sha256(bounded.encode()).hexdigest(),
            len(bounded),
            bool(bounded.strip()),
        )

    @staticmethod
    def export(results: tuple[ExperimentResult, ...], path: Path) -> None:
        """Export aggregate metadata only; no prompt, output, or trace text."""
        payload = [
            {
                "experiment_id": _safe_id(result.experiment_id),
                "strategy_id": _safe_id(result.strategy_id),
                "task_id": _safe_id(result.task_id),
                "output_sha256": result.output_sha256,
                "output_chars": result.output_chars,
                "accepted": result.accepted,
            }
            for result in results
        ]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _safe_id(value: str) -> str:
    if not value or len(value) > 128 or any(ord(char) < 32 for char in value):
        raise ValueError("experiment metadata identifier is invalid")
    return value
