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
    timeout_seconds: int = 120
    workspace: Path = Path(".")

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "Settings":
        values = os.environ if environ is None else environ
        provider = values.get("AGI_MODEL_PROVIDER", "none").strip() or "none"
        max_steps = _positive_int(values.get("AGI_MAX_STEPS", "8"), "AGI_MAX_STEPS")
        timeout = _positive_int(values.get("AGI_TIMEOUT_SECONDS", "120"), "AGI_TIMEOUT_SECONDS")
        workspace = Path(values.get("AGI_WORKSPACE", ".")).expanduser()
        return cls(provider=provider, max_steps=max_steps, timeout_seconds=timeout, workspace=workspace)

    def redacted(self) -> dict[str, str | int]:
        return {
            "provider": self.provider,
            "max_steps": self.max_steps,
            "timeout_seconds": self.timeout_seconds,
            "workspace": str(self.workspace),
        }


def _positive_int(raw: str, name: str) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer") from exc
    if value < 1:
        raise ConfigurationError(f"{name} must be >= 1")
    return value
