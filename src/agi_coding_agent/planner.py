"""Deterministic starter planner; provider adapters can replace it later."""

from __future__ import annotations

from .models import PlanStep


def make_plan(prompt: str, max_steps: int = 8) -> tuple[PlanStep, ...]:
    if max_steps < 1:
        raise ValueError("max_steps must be >= 1")
    clean = " ".join(prompt.split())
    if not clean:
        raise ValueError("prompt must not be empty")
    candidates = (
        PlanStep("inspect", "Inspect the repository and identify relevant files", "inspect"),
        PlanStep("plan", f"Define a bounded change for: {clean}", "review"),
        PlanStep("implement", "Prepare a minimal patch (approval required)", "edit"),
        PlanStep("verify", "Run tests and review the resulting diff", "test"),
    )
    return candidates[:max_steps]
