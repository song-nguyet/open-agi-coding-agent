import pytest

from agi_coding_agent.models import Task
from agi_coding_agent.provider import (
    DryRunProvider,
    ProviderError,
    ProviderMessage,
    ProviderResponse,
    create_provider_from_env,
)
from agi_coding_agent.routing import FallbackProvider, RoutingProvider


class FailingProvider:
    def __init__(self, exc_type=ProviderError) -> None:
        self.calls = 0
        self.exc_type = exc_type

    def complete(self, task, context):
        self.calls += 1
        raise self.exc_type("provider secret api_key=sk-secret failed")


class StaticProvider:
    def __init__(self, text: str, tokens: int = 3) -> None:
        self.text = text
        self.tokens = tokens
        self.calls = 0
        self.tasks: list[str] = []
        self.contexts: list[str] = []

    def complete(self, task, context):
        self.calls += 1
        self.tasks.append(task.prompt)
        self.contexts.append(context)
        return ProviderResponse(self.text, tokens_used=self.tokens, done=True)


class ConversationProvider:
    def __init__(self, text: str) -> None:
        self.text = text
        self.calls = 0

    def complete(self, task, context):
        raise AssertionError("complete should not be called")

    def complete_conversation(self, messages):
        self.calls += 1
        return ProviderResponse(self.text, tokens_used=2, done=True)


def test_fallback_provider_uses_next_provider_on_failure() -> None:
    first = FailingProvider()
    second = StaticProvider("ok")
    fallback = FallbackProvider((first, second))
    response = fallback.complete(Task("prompt", "."), "ctx")
    assert response.text == "ok"
    assert first.calls == 1
    assert second.calls == 1


def test_fallback_provider_all_fail_reports_types_without_secrets() -> None:
    fallback = FallbackProvider((FailingProvider(), FailingProvider(OSError)))
    with pytest.raises(ProviderError) as exc_info:
        fallback.complete(Task("prompt", "."), "")
    text = str(exc_info.value)
    assert "ProviderError" in text and "OSError" in text
    assert "sk-secret" not in text
    with pytest.raises(ValueError):
        FallbackProvider(())


def test_fallback_provider_supports_structured_conversations() -> None:
    bad = FailingProvider()
    good = ConversationProvider("conversation ok")
    fallback = FallbackProvider((bad, good))
    messages = (ProviderMessage("user", "hello"),)
    response = fallback.complete_conversation(messages)
    assert response.text == "conversation ok"
    assert good.calls == 1


def test_routing_provider_picks_by_context_length() -> None:
    cheap = StaticProvider("cheap")
    strong = StaticProvider("strong")
    router = RoutingProvider(cheap, strong, threshold_chars=20)
    assert router.complete(Task("hi", "."), "").text == "cheap"
    assert cheap.calls == 1 and strong.calls == 0
    assert router.complete(Task("x" * 30, "."), "").text == "strong"
    assert strong.calls == 1
    assert router.complete(Task("hi", "."), "y" * 30).text == "strong"
    with pytest.raises(ValueError):
        RoutingProvider(cheap, strong, threshold_chars=0)


def test_factory_builds_fallback_chain_with_per_entry_models() -> None:
    provider = create_provider_from_env(
        "deepseek:deepseek-chat,openrouter:qwen/qwen-2.5-coder",
        {
            "DEEPSEEK_API_KEY": "dk",
            "OPENROUTER_API_KEY": "ok",
            "AGI_MODEL_NAME": "ignored-global",
        },
    )
    assert isinstance(provider, FallbackProvider)
    first, second = provider.providers
    assert first.base_url == "https://api.deepseek.com/v1"
    assert first.model == "deepseek-chat"
    assert second.base_url == "https://openrouter.ai/api/v1"
    assert second.model == "qwen/qwen-2.5-coder"
    assert isinstance(
        create_provider_from_env("none", {}),
        DryRunProvider,
    )


def test_routing_provider_advertises_tools_to_both_providers(tmp_path) -> None:
    from agi_coding_agent.coding_tools import advertise_tool_specs, workspace_registry
    from agi_coding_agent.tools import WorkspaceTools

    class ToolAwareProvider(StaticProvider):
        def __init__(self, text: str) -> None:
            super().__init__(text)
            self.tools: tuple[object, ...] = ()

    cheap = ToolAwareProvider("cheap")
    strong = ToolAwareProvider("strong")
    router = RoutingProvider(cheap, strong)
    registry = workspace_registry(WorkspaceTools(tmp_path))
    advertise_tool_specs(router, registry)
    expected = ["read_file", "write_file", "search_files", "replace_in_file", "run_shell"]
    assert [spec.name for spec in cheap.tools] == expected
    assert [spec.name for spec in strong.tools] == expected


def test_factory_supports_colon_in_model_for_local_provider() -> None:
    provider = create_provider_from_env(
        "ollama:llama3:8b",
        {"AGI_MODEL_NAME": "ignored"},
    )
    # single provider chain element without comma returns concrete provider
    assert provider.model == "llama3:8b"


def test_factory_builds_routing_provider_from_env() -> None:
    provider = create_provider_from_env(
        "route",
        {
            "AGI_MODEL_CHEAP": "deepseek:deepseek-chat",
            "AGI_MODEL_STRONG": "openrouter:qwen/qwen-2.5-coder",
            "AGI_MODEL_ROUTE_THRESHOLD": "120",
            "DEEPSEEK_API_KEY": "dk",
            "OPENROUTER_API_KEY": "ok",
        },
    )
    assert isinstance(provider, RoutingProvider)
    assert provider.threshold_chars == 120
    assert provider.cheap.base_url == "https://api.deepseek.com/v1"
    assert provider.strong.model == "qwen/qwen-2.5-coder"
    with pytest.raises(ValueError):
        create_provider_from_env("route", {"AGI_MODEL_CHEAP": "deepseek:x", "DEEPSEEK_API_KEY": "k"})
    with pytest.raises(ValueError):
        create_provider_from_env(
            "route",
            {
                "AGI_MODEL_CHEAP": "ollama:a",
                "AGI_MODEL_STRONG": "ollama:b",
                "AGI_MODEL_ROUTE_THRESHOLD": "0",
            },
        )


def test_factory_route_wraps_retries_once() -> None:
    from agi_coding_agent.routing import RetryProvider

    provider = create_provider_from_env(
        "route",
        {
            "AGI_MODEL_CHEAP": "ollama:a",
            "AGI_MODEL_STRONG": "ollama:b",
            "AGI_MODEL_RETRIES": "2",
        },
    )
    assert isinstance(provider, RetryProvider)
    assert isinstance(provider.provider, RoutingProvider)
    assert not isinstance(provider.provider.cheap, RetryProvider)
