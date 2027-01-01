"""Validated settings with safe, offline defaults."""

from __future__ import annotations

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
        return cls(
            provider=provider,
            max_steps=max_steps,
            max_tokens=max_tokens,
            timeout_seconds=timeout,
            workspace=workspace,
        )

    def redacted(self) -> dict[str, str | int]:
        return {
            "provider": self.provider,
            "max_steps": self.max_steps,
            "max_tokens": self.max_tokens,
            "timeout_seconds": self.timeout_seconds,
            "workspace": str(self.workspace),
        }


def _bounded_int(raw: str, name: str, minimum: int, maximum: int) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer") from exc
    if value < minimum or value > maximum:
        raise ConfigurationError(f"{name} must be between {minimum} and {maximum}")
    return value
