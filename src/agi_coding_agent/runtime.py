"""Bounded, cancellable orchestration runtime."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from threading import Event as ThreadEvent
from time import monotonic
from typing import Any, Protocol, cast

from .models import Event, Task
from .policy import Policy
from .provider import DryRunProvider, ModelProvider, ProviderMessage, ProviderResponse
from .registry import ToolRegistry
from .tracing import EventSink, redact

MAX_OBSERVATION_CHARS = 8_000
OMITTED_CONTEXT_MARKER = "[earlier context omitted]\n"


def _append_context(current: str, piece: str, limit: int | None) -> str:
    combined = f"{current}\n{piece}".strip() if current else piece
    if limit is None or len(combined) <= limit:
        return combined
    return _clip_text(combined, limit)


def _clip_text(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    if limit <= len(OMITTED_CONTEXT_MARKER):
        return text[-limit:]
    return OMITTED_CONTEXT_MARKER + text[-(limit - len(OMITTED_CONTEXT_MARKER)):]


def _message_size(message: ProviderMessage) -> int:
    return len(message.content) + sum(
        len(call.name) + len(str(call.arguments)) for call in message.tool_calls
    )


def _trim_messages(
    messages: list[ProviderMessage], limit: int | None
) -> tuple[ProviderMessage, ...]:
    if limit is None or not messages:
        return tuple(messages)
    first = messages[0]
    first_size = _message_size(first)
    if first_size > limit:
        non_content = first_size - len(first.content)
        first = ProviderMessage(
            first.role,
            _clip_text(first.content, max(0, limit - non_content)),
            first.tool_calls,
            first.tool_call_id,
            first.tool_name,
        )
        first_size = _message_size(first)
    budget = max(0, limit - first_size)
    groups: list[list[ProviderMessage]] = []
    index = 0
    tail = messages[1:]
    while index < len(tail):
        message = tail[index]
        if message.role == "assistant" and message.tool_calls:
            group = [message]
            index += 1
            while index < len(tail) and tail[index].role == "tool":
                group.append(tail[index])
                index += 1
            groups.append(group)
        elif message.role == "tool":
            index += 1
        else:
            groups.append([message])
            index += 1
    kept: list[list[ProviderMessage]] = []
    used = 0
    for group in reversed(groups):
        size = sum(_message_size(message) for message in group)
        remaining = budget - used
        if size <= remaining:
            kept.append(group)
            used += size
            continue
        if remaining > 0 and group[-1].role == "tool":
            prefix_size = sum(_message_size(message) for message in group[:-1])
            last = group[-1]
            non_content = _message_size(last) - len(last.content)
            available = remaining - prefix_size - non_content
            if available >= 1:
                clipped_last = ProviderMessage(
                    last.role,
                    _clip_text(last.content, available),
                    last.tool_calls,
                    last.tool_call_id,
                    last.tool_name,
                )
                candidate = [*group[:-1], clipped_last]
                candidate_size = sum(_message_size(message) for message in candidate)
                if candidate_size <= remaining:
                    kept.append(candidate)
                    used += candidate_size
                    break
        if not kept and not group[0].tool_calls and group[0].role != "tool":
            message = group[0]
            non_content = _message_size(message) - len(message.content)
            clipped = ProviderMessage(
                message.role,
                _clip_text(message.content, max(0, remaining - non_content)),
                message.tool_calls,
                message.tool_call_id,
                message.tool_name,
            )
            if _message_size(clipped) <= remaining:
                kept.append([clipped])
        break
    flat = [message for group in reversed(kept) for message in group]
    return (first, *flat)

class RuntimeLimitError(RuntimeError):
    """Raised when a task exceeds a configured runtime budget."""


class _ConversationProvider(Protocol):
    def complete_conversation(self, messages: tuple[ProviderMessage, ...]) -> ProviderResponse:
        ...


@dataclass(frozen=True)
class Pricing:
    """USD cost per million input/output tokens."""

    input_per_million: float
    output_per_million: float

    def __post_init__(self) -> None:
        for value in (self.input_per_million, self.output_per_million):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))
                or value < 0
            ):
                raise ValueError("pricing values must be finite non-negative numbers")


@dataclass
class AgentState:
    """Mutable state kept inside one bounded task execution."""

    task_id: str
    step_count: int = 0
    tokens_used: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    context: str = ""
    events: list[Event] = field(default_factory=list)
    completed: bool = False
    cost_usd: float = 0.0


@dataclass(frozen=True)
class RuntimeConfig:
    max_steps: int = 8
    max_tokens: int = 4096
    timeout_seconds: float = 120.0
    max_cost_usd: float | None = None
    pricing: Pricing | None = None
    max_context_chars: int | None = None

    def __post_init__(self) -> None:
        if (
            self.max_steps < 1
            or self.max_tokens < 1
            or not math.isfinite(self.timeout_seconds)
            or self.timeout_seconds <= 0
        ):
            raise ValueError("runtime budgets must be positive and finite")
        if self.max_context_chars is not None and (
            isinstance(self.max_context_chars, bool)
            or not isinstance(self.max_context_chars, int)
            or self.max_context_chars < 1
        ):
            raise ValueError("max_context_chars must be a positive integer")
        if self.pricing is not None and not isinstance(self.pricing, Pricing):
            raise ValueError("pricing must be a Pricing instance")
        if self.max_cost_usd is not None:
            if (
                isinstance(self.max_cost_usd, bool)
                or not isinstance(self.max_cost_usd, (int, float))
                or not math.isfinite(float(self.max_cost_usd))
                or self.max_cost_usd <= 0
            ):
                raise ValueError("max_cost_usd must be a positive finite number")
            if self.pricing is None:
                raise ValueError("pricing is required when max_cost_usd is configured")


@dataclass(frozen=True)
class RuntimeResult:
    task_id: str
    status: str
    response: str
    state: AgentState


class BoundedRuntime:
    """Execute provider turns with optional policy-checked tool calls."""

    def __init__(self, config: RuntimeConfig | None = None) -> None:
        self.config = config or RuntimeConfig()

    def run(
        self,
        task: Task,
        provider: ModelProvider | None = None,
        cancel_event: ThreadEvent | None = None,
        tools: ToolRegistry | None = None,
        policy: Policy | None = None,
        sink: EventSink | None = None,
    ) -> RuntimeResult:
        provider = provider or DryRunProvider()
        cancel_event = cancel_event or ThreadEvent()
        active_policy = policy or Policy()
        state = AgentState(task_id=task.task_id)
        conversation = (
            cast(_ConversationProvider, provider)
            if callable(getattr(provider, "complete_conversation", None))
            else None
        )
        messages: list[ProviderMessage] = [ProviderMessage("user", task.prompt)]
        started = monotonic()
        last_response = ""

        def record_event(event: Event) -> None:
            state.events.append(event)
            if sink is not None:
                sink.emit(event)

        while not state.completed:
            if cancel_event.is_set():
                record_event(Event("task.cancelled", "Task cancelled before the next provider turn"))
                return RuntimeResult(task.task_id, "cancelled", last_response, state)
            if monotonic() - started >= self.config.timeout_seconds:
                raise RuntimeLimitError("task exceeded timeout budget")
            if state.step_count >= self.config.max_steps:
                raise RuntimeLimitError("task exceeded step budget")
            if conversation is not None:
                response: ProviderResponse = conversation.complete_conversation(
                    _trim_messages(messages, self.config.max_context_chars)
                )
            else:
                response = provider.complete(task, state.context)
            if response.tokens_used < 0:
                raise ValueError("provider returned a negative token count")
            if response.input_tokens < 0 or response.output_tokens < 0:
                raise ValueError("provider returned a negative token split count")
            if state.tokens_used + response.tokens_used > self.config.max_tokens:
                raise RuntimeLimitError("task exceeded token budget")
            turn_cost = 0.0
            if self.config.pricing is not None:
                turn_cost = (
                    response.input_tokens * self.config.pricing.input_per_million
                    + response.output_tokens * self.config.pricing.output_per_million
                ) / 1_000_000.0
                if (
                    self.config.max_cost_usd is not None
                    and state.cost_usd + turn_cost > self.config.max_cost_usd + 1e-12
                ):
                    raise RuntimeLimitError("task exceeded cost budget")
            state.step_count += 1
            state.tokens_used += response.tokens_used
            state.input_tokens += response.input_tokens
            state.output_tokens += response.output_tokens
            state.cost_usd += turn_cost
            last_response = response.text
            if response.text:
                state.context = _append_context(
                    state.context, response.text, self.config.max_context_chars
                )
            if conversation is not None:
                messages.append(
                    ProviderMessage("assistant", response.text, response.tool_calls)
                )
            record_event(
                Event(
                    "provider.completed",
                    "Provider turn completed",
                    metadata={"step": state.step_count, "tokens_used": response.tokens_used},
                )
            )
            if response.tool_calls:
                for call in response.tool_calls:
                    if tools is None:
                        observation = f"tool {call.name} unavailable: no tool registry configured"
                        record_event(
                            Event("tool.denied", "Tool call rejected", metadata={"tool": call.name})
                        )
                    else:
                        result = tools.invoke(call, active_policy)
                        observation = redact(f"tool {call.name} ok={result.ok}: {result.output}")[
                            :MAX_OBSERVATION_CHARS
                        ]
                        record_event(
                            Event(
                                "tool.completed",
                                "Tool call completed",
                                metadata={"tool": call.name, "ok": result.ok},
                            )
                        )
                    state.context = _append_context(
                        state.context,
                        "Observation: " + observation,
                        self.config.max_context_chars,
                    )
                    if conversation is not None:
                        messages.append(
                            ProviderMessage(
                                "tool",
                                observation,
                                tool_call_id=call.call_id,
                                tool_name=call.name,
                            )
                        )
            state.completed = response.done and not response.tool_calls
        record_event(Event("task.completed", "Task completed within configured budgets"))
        return RuntimeResult(task.task_id, "completed", last_response, state)


def result_to_dict(result: RuntimeResult) -> dict[str, Any]:
    return {
        "task_id": result.task_id,
        "status": result.status,
        "response": redact(result.response, 8_000),
        "step_count": result.state.step_count,
        "tokens_used": result.state.tokens_used,
        "cost_usd": result.state.cost_usd,
        "events": [event.to_dict() for event in result.state.events],
    }


def resolve_pricing(
    input_per_million: float | None,
    output_per_million: float | None,
    max_cost_usd: float | None,
) -> tuple[Pricing | None, float | None]:
    if (input_per_million is None) != (output_per_million is None):
        raise ValueError("both price input and output per million are required")
    pricing = (
        Pricing(input_per_million, output_per_million)
        if input_per_million is not None and output_per_million is not None
        else None
    )
    if max_cost_usd is not None:
        if (
            isinstance(max_cost_usd, bool)
            or not isinstance(max_cost_usd, (int, float))
            or not math.isfinite(float(max_cost_usd))
            or max_cost_usd <= 0
        ):
            raise ValueError("max_cost_usd must be a positive finite number")
        if pricing is None:
            raise ValueError("price input/output per million are required when --max-cost-usd is set")
    return pricing, max_cost_usd
