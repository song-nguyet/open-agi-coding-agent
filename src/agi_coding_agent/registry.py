"""Typed tool registry with explicit capability checks."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .policy import Policy, PolicyViolation


@dataclass(frozen=True)
class ToolSpec:
    name: str
    capability: str
    description: str = ""
    parameters: dict[str, Any] = field(default_factory=lambda: {"type": "object"})


@dataclass(frozen=True)
class ToolCall:
    call_id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    name: str
    ok: bool
    output: str


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, tuple[ToolSpec, Callable[[dict[str, Any]], str]]] = {}

    def register(self, spec: ToolSpec, handler: Callable[[dict[str, Any]], str]) -> None:
        if not spec.name or spec.name in self._tools:
            raise ValueError("tool name must be unique and non-empty")
        self._tools[spec.name] = (spec, handler)

    def specs(self) -> tuple[ToolSpec, ...]:
        return tuple(spec for spec, _ in self._tools.values())

    def invoke(self, call: ToolCall, policy: Policy) -> ToolResult:
        if call.name not in self._tools:
            return ToolResult(call.call_id, call.name, False, "unknown tool")
        spec, handler = self._tools[call.name]
        if spec.capability == "write":
            try:
                policy.require_write()
            except PolicyViolation as exc:
                return ToolResult(call.call_id, call.name, False, str(exc))
        elif spec.capability == "shell":
            try:
                policy.require_shell()
            except PolicyViolation as exc:
                return ToolResult(call.call_id, call.name, False, str(exc))
        try:
            return ToolResult(call.call_id, call.name, True, handler(call.arguments))
        except (PolicyViolation, ValueError, KeyError) as exc:
            return ToolResult(call.call_id, call.name, False, str(exc))
