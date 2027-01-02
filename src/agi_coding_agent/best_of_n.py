"""Best-of-N independent verified samples with workspace restore."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from .execution import SandboxFactory
from .policy import Policy
from .provider import ModelProvider
from .runtime import Pricing
from .verified_runner import (
    VerificationCheck,
    VerifiedCodingRunner,
    VerifiedRunError,
    VerifyCommand,
)


class BestOfNError(ValueError):
    """Raised when best-of-N configuration or request is invalid."""


@dataclass(frozen=True)
class SampleOutcome:
    sample_index: int
    passed: bool
    checks: tuple[VerificationCheck, ...] = ()
    error: str | None = None
    steps: int = 0
    tokens_used: int = 0
    cost_usd: float = 0.0


@dataclass(frozen=True)
class BestOfNResult:
    schema_version: int
    status: Literal["passed", "failed"]
    total_samples: int
    selected_sample: int | None
    samples: tuple[SampleOutcome, ...]
    restored: bool
    steps: int = 0
    tokens_used: int = 0
    cost_usd: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )


class BestOfNRunner:
    """Keep the first passing sample, checking reported spend between samples.

    A sample already in flight can take the total above the stopping threshold.
    """

    def __init__(
        self,
        *,
        workspace: Path,
        provider: ModelProvider,
        policy: Policy,
        checkpoints_dir: Path,
        verify_commands: tuple[VerifyCommand, ...] | list[VerifyCommand],
        samples: int = 3,
        max_steps: int = 8,
        max_tokens: int = 4096,
        timeout_seconds: float = 120.0,
        check_timeout_seconds: float = 120.0,
        sandbox_factory: SandboxFactory | None = None,
        context_provider: Callable[[str], str] | None = None,
        trace_path: Path | None = None,
        pricing: Pricing | None = None,
        max_cost_usd: float | None = None,
        max_total_cost_usd: float | None = None,
        max_context_chars: int | None = None,
        extended_tools: bool = True,
    ) -> None:
        if samples < 1 or samples > 50:
            raise BestOfNError("samples must be between 1 and 50")
        commands = tuple(verify_commands)
        if not commands:
            raise BestOfNError("verify_commands must not be empty")
        if max_total_cost_usd is not None:
            if pricing is None:
                raise BestOfNError("pricing is required when max_total_cost_usd is configured")
            if (
                isinstance(max_total_cost_usd, bool)
                or not math.isfinite(max_total_cost_usd)
                or max_total_cost_usd <= 0
            ):
                raise BestOfNError("max_total_cost_usd must be a positive finite number")
        try:
            self._runner = VerifiedCodingRunner(
                workspace=workspace,
                provider=provider,
                policy=policy,
                checkpoints_dir=checkpoints_dir,
                verify_commands=commands,
                max_attempts=1,
                max_steps=max_steps,
                max_tokens=max_tokens,
                timeout_seconds=timeout_seconds,
                check_timeout_seconds=check_timeout_seconds,
                restore_on_failure=True,
                sandbox_factory=sandbox_factory,
                context_provider=context_provider,
                trace_path=trace_path,
                pricing=pricing,
                max_cost_usd=max_cost_usd,
                max_context_chars=max_context_chars,
                extended_tools=extended_tools,
            )
        except VerifiedRunError as exc:
            raise BestOfNError(str(exc)) from exc
        self.samples = samples
        self.max_total_cost_usd = max_total_cost_usd

    def run(self, prompt: str) -> BestOfNResult:
        if not prompt.strip():
            raise BestOfNError("prompt must not be empty")
        outcomes: list[SampleOutcome] = []
        spent = 0.0
        for index in range(1, self.samples + 1):
            if self.max_total_cost_usd is not None and spent >= self.max_total_cost_usd:
                break
            sample_prompt = f"{prompt}\n\nIndependent sample {index} of {self.samples}."
            result = self._runner.run(sample_prompt)
            spent += result.cost_usd
            attempt = result.attempts[-1] if result.attempts else None
            passed = result.status == "passed"
            outcomes.append(
                SampleOutcome(
                    index,
                    passed,
                    attempt.checks if attempt is not None else (),
                    attempt.error if attempt is not None else None,
                    result.steps,
                    result.tokens_used,
                    result.cost_usd,
                )
            )
            if passed:
                return BestOfNResult(
                    1,
                    "passed",
                    self.samples,
                    index,
                    tuple(outcomes),
                    False,
                    sum(item.steps for item in outcomes),
                    sum(item.tokens_used for item in outcomes),
                    spent,
                )
        return BestOfNResult(
            1,
            "failed",
            self.samples,
            None,
            tuple(outcomes),
            True,
            sum(item.steps for item in outcomes),
            sum(item.tokens_used for item in outcomes),
            spent,
        )
