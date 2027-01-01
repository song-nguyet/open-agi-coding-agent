"""Provider fallback chains and deterministic context-length routing."""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from typing import cast

from .models import Task
from .provider import ModelProvider, ProviderError, ProviderMessage, ProviderResponse


class FallbackProvider:
    """Try providers in order; all failures surface only exception type names."""

    def __init__(self, providers: tuple[ModelProvider, ...] | list[ModelProvider]) -> None:
        chain = tuple(providers)
        if not chain:
            raise ValueError("fallback provider chain must not be empty")
        self.providers = chain

    @property
    def tools(self) -> tuple[object, ...]:
        return tuple(getattr(self.providers[0], "tools", ()))

    @tools.setter
    def tools(self, value: tuple[object, ...]) -> None:
        for provider in self.providers:
            if hasattr(provider, "tools"):
                try:
                    provider.tools = value
                except (AttributeError, TypeError):
                    continue

    def complete(self, task: Task, context: str) -> ProviderResponse:
        errors: list[str] = []
        for provider in self.providers:
            try:
                return provider.complete(task, context)
            except Exception as exc:  # noqa: BLE001 - sanitize provider failure chain
                errors.append(type(exc).__name__)
        raise ProviderError("all providers failed: " + ",".join(errors))

    def complete_conversation(
        self, messages: tuple[ProviderMessage, ...]
    ) -> ProviderResponse:
        errors: list[str] = []
        for provider in self.providers:
            method = getattr(provider, "complete_conversation", None)
            if not callable(method):
                errors.append(type(provider).__name__)
                continue
            try:
                return cast(ProviderResponse, method(messages))
            except Exception as exc:  # noqa: BLE001 - sanitize provider failure chain
                errors.append(type(exc).__name__)
        raise ProviderError("all providers failed: " + ",".join(errors))


class RoutingProvider:
    """Choose a cheap or strong provider based on deterministic input size."""

    def __init__(
        self,
        cheap: ModelProvider,
        strong: ModelProvider,
        *,
        threshold_chars: int = 4_000,
    ) -> None:
        if (
            isinstance(threshold_chars, bool)
            or not isinstance(threshold_chars, int)
            or threshold_chars < 1
        ):
            raise ValueError("threshold_chars must be a positive integer")
        self.cheap = cheap
        self.strong = strong
        self.threshold_chars = threshold_chars

    @property
    def tools(self) -> tuple[object, ...]:
        return tuple(getattr(self.cheap, "tools", ()))

    @tools.setter
    def tools(self, value: tuple[object, ...]) -> None:
        for provider in (self.cheap, self.strong):
            if hasattr(provider, "tools"):
                try:
                    provider.tools = value
                except (AttributeError, TypeError):
                    continue

    def _choose(self, size: int) -> ModelProvider:
        return self.strong if size > self.threshold_chars else self.cheap

    def complete(self, task: Task, context: str) -> ProviderResponse:
        return self._choose(len(task.prompt) + len(context)).complete(task, context)

    def complete_conversation(
        self, messages: tuple[ProviderMessage, ...]
    ) -> ProviderResponse:
        size = sum(len(message.content) for message in messages)
        chosen = self._choose(size)
        method = getattr(chosen, "complete_conversation", None)
        if not callable(method):
            raise ProviderError("routed provider does not support structured conversations")
        return cast(ProviderResponse, method(messages))


class RetryProvider:
    """Retry transient provider failures with deterministic exponential backoff."""

    def __init__(
        self,
        provider: ModelProvider,
        *,
        max_attempts: int = 3,
        base_delay_seconds: float = 0.5,
        max_delay_seconds: float = 5.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if (
            isinstance(max_attempts, bool)
            or not isinstance(max_attempts, int)
            or max_attempts < 1
        ):
            raise ValueError("max_attempts must be a positive integer")
        if (
            isinstance(base_delay_seconds, bool)
            or isinstance(max_delay_seconds, bool)
            or not isinstance(base_delay_seconds, (int, float))
            or not isinstance(max_delay_seconds, (int, float))
            or not math.isfinite(float(base_delay_seconds))
            or not math.isfinite(float(max_delay_seconds))
            or base_delay_seconds < 0
            or max_delay_seconds < base_delay_seconds
        ):
            raise ValueError("delay bounds must be finite, non-negative, and ordered")
        self.provider = provider
        self.max_attempts = max_attempts
        self.base_delay_seconds = base_delay_seconds
        self.max_delay_seconds = max_delay_seconds
        self.sleep = sleep

    @property
    def tools(self) -> tuple[object, ...]:
        return tuple(getattr(self.provider, "tools", ()))

    @tools.setter
    def tools(self, value: tuple[object, ...]) -> None:
        if hasattr(self.provider, "tools"):
            try:
                self.provider.tools = value
            except (AttributeError, TypeError):
                return

    def _delay(self, attempt: int) -> float:
        return float(min(self.max_delay_seconds, self.base_delay_seconds * (2 ** (attempt - 1))))

    def complete(self, task: Task, context: str) -> ProviderResponse:
        errors: list[str] = []
        for attempt in range(1, self.max_attempts + 1):
            try:
                return self.provider.complete(task, context)
            except (ProviderError, OSError, TimeoutError) as exc:
                errors.append(type(exc).__name__)
                if attempt < self.max_attempts:
                    self.sleep(self._delay(attempt))
        raise ProviderError("provider failed after retries: " + ",".join(errors))

    def complete_conversation(
        self, messages: tuple[ProviderMessage, ...]
    ) -> ProviderResponse:
        method = getattr(self.provider, "complete_conversation", None)
        if not callable(method):
            raise ProviderError("provider does not support structured conversations")
        errors: list[str] = []
        for attempt in range(1, self.max_attempts + 1):
            try:
                return cast(ProviderResponse, method(messages))
            except (ProviderError, OSError, TimeoutError) as exc:
                errors.append(type(exc).__name__)
                if attempt < self.max_attempts:
                    self.sleep(self._delay(attempt))
        raise ProviderError("provider failed after retries: " + ",".join(errors))
