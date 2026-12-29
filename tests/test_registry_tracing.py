from agi_coding_agent.models import Event
from agi_coding_agent.policy import Policy
from agi_coding_agent.registry import ToolCall, ToolRegistry, ToolSpec
from agi_coding_agent.tracing import MemorySink, redact


def test_tool_spec_has_default_json_object_schema() -> None:
    spec = ToolSpec("echo", "read")
    assert spec.parameters == {"type": "object"}


def test_registry_denies_write_without_policy() -> None:
    registry = ToolRegistry()
    registry.register(ToolSpec("write", "write"), lambda args: str(args["value"]))
    result = registry.invoke(ToolCall("1", "write", {"value": "x"}), Policy())
    assert not result.ok
    assert "disabled" in result.output


def test_registry_invokes_approved_tool() -> None:
    registry = ToolRegistry()
    registry.register(ToolSpec("echo", "read"), lambda args: str(args["value"]))
    result = registry.invoke(ToolCall("1", "echo", {"value": "ok"}), Policy())
    assert result.ok and result.output == "ok"


def test_trace_redacts_secrets() -> None:
    sink = MemorySink()
    sink.emit(Event("test", "token=super-secret", metadata={"api_key": "abc"}))
    assert "super-secret" not in sink.events[0].message
    assert "abc" not in sink.events[0].metadata["api_key"]
    assert "[REDACTED]" in redact("token=hidden")
