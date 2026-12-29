from pathlib import Path

from agi_coding_agent.agent import Agent
from agi_coding_agent.coding_tools import workspace_registry
from agi_coding_agent.models import Task
from agi_coding_agent.policy import Policy
from agi_coding_agent.provider import ProviderResponse
from agi_coding_agent.registry import ToolCall
from agi_coding_agent.runtime import BoundedRuntime, RuntimeConfig
from agi_coding_agent.tools import WorkspaceTools


class ScriptedProvider:
    def __init__(self) -> None:
        self.calls = 0
        self.contexts: list[str] = []

    def complete(self, task, context):
        del task
        self.calls += 1
        self.contexts.append(context)
        if self.calls == 1:
            return ProviderResponse(
                "",
                tokens_used=2,
                done=False,
                tool_calls=(ToolCall("c1", "read_file", {"path": "hello.txt"}),),
            )
        return ProviderResponse("finished", tokens_used=2, done=True)


def test_runtime_executes_tool_calls_and_feeds_observations(workspace: Path) -> None:
    (workspace / "hello.txt").write_text("secret-free content", encoding="utf-8")
    tools = workspace_registry(WorkspaceTools(workspace, Policy(allow_write=True)))
    provider = ScriptedProvider()
    result = BoundedRuntime(RuntimeConfig(max_steps=4, max_tokens=20)).run(
        Task("Read hello", str(workspace)), provider, tools=tools, policy=Policy(allow_write=True)
    )
    assert result.status == "completed"
    assert provider.calls == 2
    assert "secret-free content" in provider.contexts[1]
    assert any(event.event_type == "tool.completed" for event in result.state.events)


def test_runtime_tool_call_without_registry_is_denied(workspace: Path) -> None:
    provider = ScriptedProvider()
    result = BoundedRuntime(RuntimeConfig(max_steps=3, max_tokens=20)).run(
        Task("Read hello", str(workspace)), provider
    )
    assert result.status == "completed"
    assert any(event.event_type == "tool.denied" for event in result.state.events)
    assert "no tool registry configured" in provider.contexts[1]


def test_workspace_registry_denies_write_and_shell_by_default(workspace: Path) -> None:
    tools = workspace_registry(WorkspaceTools(workspace))
    from agi_coding_agent.registry import ToolRegistry

    registry: ToolRegistry = tools
    write = registry.invoke(
        ToolCall("w1", "write_file", {"path": "new.txt", "content": "no"}),
        Policy(),
    )
    shell = registry.invoke(ToolCall("s1", "run_shell", {"argv": ["python", "-c", "print(1)"]}), Policy())
    assert write.ok is False
    assert shell.ok is False
    assert not (workspace / "new.txt").exists()


def test_agent_run_accepts_tools(workspace: Path) -> None:
    (workspace / "a.txt").write_text("alpha", encoding="utf-8")
    result = Agent(max_steps=4).run(
        Task("Read a", str(workspace)),
        provider=ScriptedProvider(),
        tools=workspace_registry(WorkspaceTools(workspace)),
        policy=Policy(),
    )
    assert result.status == "completed"


def test_runtime_bounds_conversation_history_by_context_budget(workspace: Path) -> None:
    (workspace / "big.txt").write_text("x" * 2000, encoding="utf-8")

    class ConversationProvider:
        def __init__(self) -> None:
            self.calls: list[tuple[object, ...]] = []

        def complete_conversation(self, messages):
            self.calls.append(messages)
            if len(self.calls) == 1:
                return ProviderResponse(
                    "",
                    tokens_used=1,
                    done=False,
                    tool_calls=(ToolCall("c1", "read_file", {"path": "big.txt"}),),
                )
            return ProviderResponse("done", tokens_used=1, done=True)

    provider = ConversationProvider()
    tools = workspace_registry(WorkspaceTools(workspace))
    result = BoundedRuntime(
        RuntimeConfig(max_steps=3, max_tokens=50, max_context_chars=300)
    ).run(
        Task("Read big", str(workspace)),
        provider,
        tools=tools,
        policy=Policy(),
    )
    assert result.status == "completed"
    assert len(provider.calls) == 2
    second = provider.calls[1]
    assert second[0].content == "Read big"
    total = 0
    for message in second:
        total += len(message.content)
        for call in message.tool_calls:
            total += len(call.name) + len(str(call.arguments))
    assert total <= 300
    assert any("x" * 2000 not in message.content for message in second[1:])


def test_agent_run_advertises_tool_specs_to_tool_aware_provider(workspace: Path) -> None:
    class ToolAwareProvider:
        def __init__(self) -> None:
            self.tools: tuple[object, ...] = ()

        def complete(self, task, context):
            del task, context
            return ProviderResponse("done", tokens_used=1, done=True)

    provider = ToolAwareProvider()
    result = Agent(max_steps=4).run(
        Task("Read a", str(workspace)),
        provider=provider,
        tools=workspace_registry(WorkspaceTools(workspace)),
        policy=Policy(),
    )
    assert result.status == "completed"
    assert [spec.name for spec in provider.tools] == [
        "read_file",
        "write_file",
        "search_files",
        "replace_in_file",
        "run_shell",
    ]


def test_runtime_uses_structured_conversation_when_available(workspace: Path) -> None:
    from agi_coding_agent.provider import ProviderMessage

    (workspace / "hello.txt").write_text("structured content", encoding="utf-8")

    class ConversationProvider:
        def __init__(self) -> None:
            self.calls: list[tuple[ProviderMessage, ...]] = []

        def complete(self, task, context):
            raise AssertionError("legacy complete should not be called")

        def complete_conversation(self, messages):
            self.calls.append(messages)
            if len(self.calls) == 1:
                return ProviderResponse(
                    "",
                    tokens_used=2,
                    done=False,
                    tool_calls=(ToolCall("c1", "read_file", {"path": "hello.txt"}),),
                )
            return ProviderResponse("finished", tokens_used=2, done=True)

    tools = workspace_registry(WorkspaceTools(workspace, Policy(allow_write=True)))
    provider = ConversationProvider()
    result = BoundedRuntime(RuntimeConfig(max_steps=4, max_tokens=20)).run(
        Task("Read hello", str(workspace)), provider, tools=tools, policy=Policy(allow_write=True)
    )
    assert result.status == "completed"
    assert len(provider.calls) == 2
    messages = provider.calls[1]
    assert [message.role for message in messages] == ["user", "assistant", "tool"]
    assert messages[0].content == "Read hello"
    assert messages[1].tool_calls[0].call_id == "c1"
    assert messages[1].tool_calls[0].name == "read_file"
    assert messages[2].tool_call_id == "c1"
    assert messages[2].tool_name == "read_file"
    assert "structured content" in messages[2].content
