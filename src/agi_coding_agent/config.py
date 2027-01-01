"""Validated settings with safe, offline defaults."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path


class ConfigurationError(ValueError):
    """Raised when an environment setting is invalid."""


@dataclass(frozen=True)
class Settings:
    provider: str = "none"
    max_steps: int = 8
    max_tokens: int = 4096
    timeout_seconds: int = 120
    workspace: Path = Path(".")
    max_context_chars: int | None = None
    max_cost_usd: float | None = None
    price_input_per_million: float | None = None
    price_output_per_million: float | None = None

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> Settings:
        values = os.environ if environ is None else environ
        provider = values.get("AGI_MODEL_PROVIDER", "none").strip() or "none"
        max_steps = _bounded_int(values.get("AGI_MAX_STEPS", "8"), "AGI_MAX_STEPS", 1, 128)
        max_tokens = _bounded_int(
            values.get("AGI_MAX_TOKENS", "4096"), "AGI_MAX_TOKENS", 1, 1_000_000
        )
        timeout = _bounded_int(values.get("AGI_TIMEOUT_SECONDS", "120"), "AGI_TIMEOUT_SECONDS", 1, 3600)
        workspace = Path(values.get("AGI_WORKSPACE", ".")).expanduser()
        max_context_chars = _optional_int(
            values.get("AGI_MAX_CONTEXT_CHARS"), "AGI_MAX_CONTEXT_CHARS", 1, 1_000_000
        )
        price_input = _optional_float(
            values.get("AGI_PRICE_INPUT_PER_MILLION"), "AGI_PRICE_INPUT_PER_MILLION"
        )
        price_output = _optional_float(
            values.get("AGI_PRICE_OUTPUT_PER_MILLION"), "AGI_PRICE_OUTPUT_PER_MILLION"
        )
        if (price_input is None) != (price_output is None):
            raise ConfigurationError("both AGI_PRICE_INPUT/OUTPUT_PER_MILLION are required")
        max_cost = _optional_float(values.get("AGI_MAX_COST_USD"), "AGI_MAX_COST_USD")
        if max_cost is not None and max_cost <= 0:
            raise ConfigurationError("AGI_MAX_COST_USD must be positive")
        if max_cost is not None and price_input is None:
            raise ConfigurationError("pricing is required when AGI_MAX_COST_USD is set")
        return cls(
            provider=provider,
            max_steps=max_steps,
            max_tokens=max_tokens,
            timeout_seconds=timeout,
            workspace=workspace,
            max_context_chars=max_context_chars,
            max_cost_usd=max_cost,
            price_input_per_million=price_input,
            price_output_per_million=price_output,
        )

    def redacted(self) -> dict[str, str | int | float | None]:
        return {
            "provider": self.provider,
            "max_steps": self.max_steps,
            "max_tokens": self.max_tokens,
            "timeout_seconds": self.timeout_seconds,
            "workspace": str(self.workspace),
            "max_context_chars": self.max_context_chars,
            "max_cost_usd": self.max_cost_usd,
            "price_input_per_million": self.price_input_per_million,
            "price_output_per_million": self.price_output_per_million,
        }


def _bounded_int(raw: str, name: str, minimum: int, maximum: int) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer") from exc
    if value < minimum or value > maximum:
        raise ConfigurationError(f"{name} must be between {minimum} and {maximum}")
    return value


def _optional_int(
    raw: str | None, name: str, minimum: int, maximum: int
) -> int | None:
    if raw is None or not raw.strip():
        return None
    return _bounded_int(raw, name, minimum, maximum)


def _optional_float(raw: str | None, name: str) -> float | None:
    if raw is None or not raw.strip():
        return None
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a number") from exc
    if not math.isfinite(value) or value < 0:
        raise ConfigurationError(f"{name} must be a finite non-negative number")
    return value
