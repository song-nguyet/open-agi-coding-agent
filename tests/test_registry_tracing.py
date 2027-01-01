import pytest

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


def test_trace_viewer_reads_jsonl_and_redacts(tmp_path, capsys) -> None:
    from agi_coding_agent.cli import main
    from agi_coding_agent.tracing import JsonlTraceSink

    path = tmp_path / "trace.jsonl"
    sink = JsonlTraceSink(path)
    sink.emit(Event("provider.completed", "token=secret-value", metadata={"api_key": "abc", "step": "2"}))
    exit_code = main(["trace", str(path)])
    assert exit_code == 0
    output = capsys.readouterr().out
    assert "provider.completed" in output
    assert "secret-value" not in output
    assert "abc" not in output
    assert "step=2" in output

    assert main(["trace", str(path), "--json"]) == 0
    import json

    payload = json.loads(capsys.readouterr().out)
    assert payload[0]["event_type"] == "provider.completed"
    assert "secret" not in json.dumps(payload)


def test_jsonl_trace_sink_rejects_symlink_target(tmp_path) -> None:
    from agi_coding_agent.tracing import JsonlTraceSink, TraceError

    target = tmp_path / "target.jsonl"
    target.write_text("", encoding="utf-8")
    link = tmp_path / "trace.jsonl"
    link.symlink_to(target)
    with pytest.raises(TraceError):
        JsonlTraceSink(link)
    assert target.read_text(encoding="utf-8") == ""


def test_trace_viewer_rejects_malformed_or_oversized_logs(tmp_path, capsys) -> None:
    from agi_coding_agent.cli import main

    bad = tmp_path / "bad.jsonl"
    bad.write_text("{broken\n", encoding="utf-8")
    assert main(["trace", str(bad)]) == 2
    assert "error:" in capsys.readouterr().err
    too_many = tmp_path / "many.jsonl"
    too_many.write_text(
        "\n".join('{"event_type":"x","message":"m","timestamp":"t","metadata":{}}' for _ in range(3)) + "\n",
        encoding="utf-8",
    )
    assert main(["trace", str(too_many), "--limit", "2"]) == 2
    assert "error:" in capsys.readouterr().err


def test_load_trace_rejects_oversized_files(tmp_path, monkeypatch) -> None:
    from agi_coding_agent import tracing
    from agi_coding_agent.tracing import TraceError, load_trace

    path = tmp_path / "trace.jsonl"
    path.write_text(
        '{"event_type":"x","message":"m","timestamp":"t","metadata":{}}\n' * 5,
        encoding="utf-8",
    )
    monkeypatch.setattr(tracing, "MAX_TRACE_BYTES", 100)
    with pytest.raises(TraceError):
        load_trace(path)
