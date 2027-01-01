"""Bounded retry loop with workspace checkpoints and independent verification."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from .checkpoint import WorkspaceCheckpoint
from .execution import ExecutionTask, SandboxFactory, Solver, SolverMetrics, agent_solver
from .policy import Policy
from .provider import ModelProvider
from .runtime import Pricing
from .sandbox import DockerSandbox, SandboxedWorkspaceTools, SandboxResult
from .tracing import JsonlTraceSink, redact

MAX_FEEDBACK_CHARS = 4_000
MAX_CHECK_OUTPUT_CHARS = 2_000


class VerifiedRunError(ValueError):
    """Raised when a verified run is configured or requested invalidly."""


@dataclass(frozen=True)
class VerifyCommand:
    name: str
    argv: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.name.strip() or len(self.name) > 128:
            raise VerifiedRunError("verification name must be a bounded non-empty string")
        if not self.argv or any(not part or "\x00" in part for part in self.argv):
            raise VerifiedRunError("verification argv must contain non-empty strings")


@dataclass(frozen=True)
class VerificationCheck:
    name: str
    argv: tuple[str, ...]
    passed: bool
    exit_code: int | None
    timed_out: bool
    output: str


@dataclass(frozen=True)
class AttemptRecord:
    attempt: int
    agent_status: str
    verification_passed: bool
    checks: tuple[VerificationCheck, ...]
    error: str | None = None
    steps: int = 0
    tokens_used: int = 0
    cost_usd: float = 0.0


@dataclass(frozen=True)
class VerifiedRunResult:
    schema_version: int
    status: Literal["passed", "failed"]
    attempts: tuple[AttemptRecord, ...]
    final_response: str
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


class VerifiedCodingRunner:
    """Run an agent, verify with independent commands, retry with feedback, and restore on failure."""

    def __init__(
        self,
        *,
        workspace: Path,
        provider: ModelProvider,
        policy: Policy,
        checkpoints_dir: Path,
        verify_commands: tuple[VerifyCommand, ...] | list[VerifyCommand],
        max_attempts: int = 3,
        max_steps: int = 8,
        max_tokens: int = 4096,
        timeout_seconds: float = 120.0,
        check_timeout_seconds: float = 120.0,
        restore_on_failure: bool = True,
        sandbox_factory: SandboxFactory | None = None,
        solver_factory: Callable[..., Solver] = agent_solver,
        context_provider: Callable[[str], str] | None = None,
        trace_path: Path | None = None,
        pricing: Pricing | None = None,
        max_cost_usd: float | None = None,
        max_total_cost_usd: float | None = None,
        max_context_chars: int | None = None,
        extended_tools: bool = True,
    ) -> None:
        if max_attempts < 1:
            raise VerifiedRunError("max_attempts must be positive")
        if (
            not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
            or not math.isfinite(check_timeout_seconds)
            or check_timeout_seconds <= 0
        ):
            raise VerifiedRunError("timeout_seconds and check_timeout_seconds must be positive and finite")
        if max_cost_usd is not None:
            if pricing is None:
                raise VerifiedRunError("pricing is required when max_cost_usd is configured")
            if (
                isinstance(max_cost_usd, bool)
                or not isinstance(max_cost_usd, (int, float))
                or not math.isfinite(float(max_cost_usd))
                or max_cost_usd <= 0
            ):
                raise VerifiedRunError("max_cost_usd must be positive and finite")
        if max_total_cost_usd is not None:
            if pricing is None:
                raise VerifiedRunError("pricing is required when max_total_cost_usd is configured")
            if (
                isinstance(max_total_cost_usd, bool)
                or not isinstance(max_total_cost_usd, (int, float))
                or not math.isfinite(float(max_total_cost_usd))
                or max_total_cost_usd <= 0
            ):
                raise VerifiedRunError("max_total_cost_usd must be positive and finite")
        if max_context_chars is not None and max_context_chars < 1:
            raise VerifiedRunError("max_context_chars must be positive")
        commands = tuple(verify_commands)
        if not commands:
            raise VerifiedRunError("verify_commands must not be empty")
        for command in commands:
            if not isinstance(command, VerifyCommand):
                raise VerifiedRunError("verify_commands must contain VerifyCommand values")
        workspace_resolved = workspace.expanduser().resolve(strict=True)
        if not workspace_resolved.is_dir():
            raise VerifiedRunError("workspace must be a directory")
        self.workspace = workspace_resolved
        self.provider = provider
        self.policy = policy
        self.checkpoints = WorkspaceCheckpoint(workspace_resolved, checkpoints_dir)
        self.verify_commands = commands
        self.max_attempts = max_attempts
        self.max_steps = max_steps
        self.max_tokens = max_tokens
        self.timeout_seconds = timeout_seconds
        self.check_timeout_seconds = check_timeout_seconds
        self.restore_on_failure = restore_on_failure
        self.sandbox_factory: SandboxFactory = sandbox_factory or DockerSandbox
        self.solver_factory = solver_factory
        self.context_provider = context_provider
        self.trace_sink = JsonlTraceSink(trace_path) if trace_path is not None else None
        self.pricing = pricing
        self.max_cost_usd = max_cost_usd
        self.max_total_cost_usd = max_total_cost_usd
        self.max_context_chars = max_context_chars
        self.extended_tools = extended_tools

    def _run_checks(self) -> tuple[VerificationCheck, ...]:
        tools = SandboxedWorkspaceTools(
            self.workspace, self.policy, self.sandbox_factory(self.workspace)
        )
        checks: list[VerificationCheck] = []
        for command in self.verify_commands:
            result: SandboxResult = tools.run_shell(
                list(command.argv), timeout_seconds=self.check_timeout_seconds
            )
            checks.append(
                VerificationCheck(
                    command.name,
                    tuple(redact(part, 4096) for part in command.argv),
                    result.returncode == 0 and not result.timed_out,
                    result.returncode,
                    result.timed_out,
                    redact(result.output, MAX_CHECK_OUTPUT_CHARS),
                )
            )
        return tuple(checks)

    def run(self, prompt: str) -> VerifiedRunResult:
        if not prompt.strip():
            raise VerifiedRunError("prompt must not be empty")
        self.policy.require_write()
        self.policy.require_shell()
        initial = self.checkpoints.create()
        solver_kwargs = {
            "policy": self.policy,
            "max_steps": self.max_steps,
            "max_tokens": self.max_tokens,
            "timeout_seconds": self.timeout_seconds,
            "sandbox_factory": self.sandbox_factory,
        }
        if self.trace_sink is not None:
            solver_kwargs["sink"] = self.trace_sink
        if self.pricing is not None:
            solver_kwargs["pricing"] = self.pricing
        if self.max_cost_usd is not None:
            solver_kwargs["max_cost_usd"] = self.max_cost_usd
        if self.max_context_chars is not None:
            solver_kwargs["max_context_chars"] = self.max_context_chars
        solver_kwargs["extended_tools"] = self.extended_tools
        solver = self.solver_factory(self.provider, **solver_kwargs)
        base_prompt = prompt
        if self.context_provider is not None:
            context_text = self.context_provider(prompt)
            if not isinstance(context_text, str):
                raise VerifiedRunError("context_provider must return text")
            if context_text.strip():
                base_prompt = f"{prompt}\n\nRepository context:\n{context_text.strip()}"
        attempts: list[AttemptRecord] = []
        feedback = ""
        for attempt in range(1, self.max_attempts + 1):
            if self.max_total_cost_usd is not None:
                spent = sum(item.cost_usd for item in attempts)
                if spent >= self.max_total_cost_usd - 1e-12:
                    break
            text = base_prompt
            if feedback:
                text = (
                    f"{base_prompt}\n\nPrevious attempt failed verification. "
                    f"Fix the following issues and try again:\n{feedback}"
                )
            metrics = SolverMetrics()
            checks: tuple[VerificationCheck, ...] = ()
            passed = False
            try:
                outcome = solver(
                    ExecutionTask(f"verified-{attempt}", text, self.workspace, ()),
                    self.workspace,
                )
                if outcome is not None:
                    if not isinstance(outcome, SolverMetrics):
                        raise TypeError("solver must return SolverMetrics or None")
                    metrics = outcome
                agent_status = "completed"
                error: str | None = None
            except Exception as exc:  # noqa: BLE001 - record stable per-attempt failure code
                agent_status = "failed"
                error = type(exc).__name__
            else:
                try:
                    checks = self._run_checks()
                except Exception as exc:  # noqa: BLE001 - verification errors fail closed
                    error = type(exc).__name__
                else:
                    passed = all(check.passed for check in checks)
            attempts.append(
                AttemptRecord(
                    attempt,
                    agent_status,
                    passed,
                    checks,
                    error,
                    metrics.steps,
                    metrics.tokens_used,
                    metrics.cost_usd,
                )
            )
            if passed:
                return VerifiedRunResult(
                    1,
                    "passed",
                    tuple(attempts),
                    "verification passed",
                    False,
                    sum(item.steps for item in attempts),
                    sum(item.tokens_used for item in attempts),
                    sum(item.cost_usd for item in attempts),
                )
            failures = [check for check in checks if not check.passed]
            if failures:
                feedback = "\n".join(
                    f"{check.name}: exit_code={check.exit_code} timed_out={check.timed_out}\n"
                    f"{check.output}"
                    for check in failures
                )[:MAX_FEEDBACK_CHARS]
            elif agent_status == "completed":
                feedback = f"Verifier did not complete: {error or 'unknown error'}"
            else:
                feedback = f"Agent did not complete: {error or 'unknown error'}"
            if attempt < self.max_attempts:
                self.checkpoints.restore(initial.checkpoint_id)
        restored = False
        if self.restore_on_failure:
            self.checkpoints.restore(initial.checkpoint_id)
            restored = True
        return VerifiedRunResult(
            1,
            "failed",
            tuple(attempts),
            "",
            restored,
            sum(item.steps for item in attempts),
            sum(item.tokens_used for item in attempts),
            sum(item.cost_usd for item in attempts),
        )
