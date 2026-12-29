import json

import pytest

from agi_coding_agent.models import Task
from agi_coding_agent.provider import (
    PROVIDER_PRESETS,
    AnthropicProvider,
    GeminiProvider,
    OpenAICompatibleProvider,
    create_provider_from_env,
)
from agi_coding_agent.registry import ToolSpec


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_major_provider_presets_exist() -> None:
    expected = {
        "openai",
        "anthropic",
        "gemini",
        "deepseek",
        "groq",
        "mistral",
        "openrouter",
        "together",
        "fireworks",
        "perplexity",
        "xai",
        "ollama",
        "lmstudio",
        "vllm",
        "llamacpp",
        "azure-openai",
        "github-models",
        "cerebras",
        "sambanova",
        "nebius",
        "moonshot",
        "zhipu",
        "dashscope",
        "minimax",
        "huggingface",
        "openai-compatible",
    }
    assert expected <= set(PROVIDER_PRESETS)


def test_factory_builds_openai_compatible_with_vendor_key(monkeypatch) -> None:
    provider = create_provider_from_env(
        "deepseek",
        {"DEEPSEEK_API_KEY": "vendor-key", "AGI_MODEL_NAME": "deepseek-chat"},
    )
    assert isinstance(provider, OpenAICompatibleProvider)
    assert provider.base_url == "https://api.deepseek.com/v1"
    assert provider.model == "deepseek-chat"
    assert provider._api_key == "vendor-key"


def test_factory_requires_model_and_handles_none() -> None:
    from agi_coding_agent.provider import DryRunProvider

    assert isinstance(create_provider_from_env("none", {}), DryRunProvider)
    with pytest.raises(ValueError):
        create_provider_from_env("openai", {"OPENAI_API_KEY": "k"})
    with pytest.raises(ValueError):
        create_provider_from_env("not-a-provider", {"AGI_MODEL_NAME": "m"})


def test_factory_azure_uses_api_key_header_and_custom_base() -> None:
    provider = create_provider_from_env(
        "azure-openai",
        {
            "AZURE_OPENAI_API_KEY": "azure-key",
            "AGI_MODEL_BASE_URL": "https://example.openai.azure.com/openai/deployments/d",
            "AGI_MODEL_NAME": "gpt",
        },
    )
    assert isinstance(provider, OpenAICompatibleProvider)
    assert provider.auth_style == "api-key"


def test_anthropic_provider_parses_text_and_tool_calls(monkeypatch) -> None:
    captured = {}

    def fake_urlopen(req, timeout):
        captured["url"] = req.full_url
        captured["headers"] = {k.lower(): v for k, v in req.header_items()}
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return FakeResponse(
            {
                "content": [
                    {"type": "text", "text": "checking"},
                    {"type": "tool_use", "id": "toolu_1", "name": "read_file", "input": {"path": "a.py"}},
                ],
                "stop_reason": "tool_use",
                "usage": {"input_tokens": 10, "output_tokens": 5},
            }
        )

    monkeypatch.setattr("agi_coding_agent.provider.request.urlopen", fake_urlopen)
    schema = {
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
    }
    provider = AnthropicProvider(
        "sk-ant",
        "claude-test",
        tools=(ToolSpec("read_file", "read", "read", parameters=schema),),
    )
    result = provider.complete(Task("inspect", "."), "")
    assert result.text == "checking"
    assert result.tokens_used == 15
    assert result.done is False
    assert result.tool_calls[0].call_id == "toolu_1"
    assert result.tool_calls[0].name == "read_file"
    assert result.tool_calls[0].arguments == {"path": "a.py"}
    assert captured["url"] == "https://api.anthropic.com/v1/messages"
    assert captured["headers"]["x-api-key"] == "sk-ant"
    assert captured["headers"]["anthropic-version"] == "2023-06-01"
    assert captured["body"]["tools"][0]["name"] == "read_file"
    assert captured["body"]["tools"][0]["input_schema"] == schema


def test_anthropic_provider_serializes_conversation_messages(monkeypatch) -> None:
    from agi_coding_agent.provider import ProviderMessage
    from agi_coding_agent.registry import ToolCall

    captured = {}

    def fake_urlopen(req, timeout):
        del timeout
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return FakeResponse(
            {
                "content": [{"type": "text", "text": "done"}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            }
        )

    monkeypatch.setattr("agi_coding_agent.provider.request.urlopen", fake_urlopen)
    provider = AnthropicProvider("sk-ant", "claude-test")
    provider.complete_conversation(
        (
            ProviderMessage("user", "inspect"),
            ProviderMessage(
                "assistant",
                "checking",
                tool_calls=(ToolCall("c1", "read_file", {"path": "a.py"}),),
            ),
            ProviderMessage("tool", "file content", tool_call_id="c1", tool_name="read_file"),
        )
    )
    messages = captured["body"]["messages"]
    assert [message["role"] for message in messages] == ["user", "assistant", "user"]
    assert messages[0]["content"] == "inspect"
    assert messages[1]["content"] == [
        {"type": "text", "text": "checking"},
        {"type": "tool_use", "id": "c1", "name": "read_file", "input": {"path": "a.py"}},
    ]
    assert messages[2]["content"] == [
        {"type": "tool_result", "tool_use_id": "c1", "content": "file content"}
    ]


def test_gemini_provider_serializes_conversation_messages(monkeypatch) -> None:
    from agi_coding_agent.provider import ProviderMessage
    from agi_coding_agent.registry import ToolCall

    captured = {}

    def fake_urlopen(req, timeout):
        del timeout
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return FakeResponse(
            {
                "candidates": [
                    {"content": {"parts": [{"text": "done"}]}, "finishReason": "STOP"}
                ],
                "usageMetadata": {"totalTokenCount": 1},
            }
        )

    monkeypatch.setattr("agi_coding_agent.provider.request.urlopen", fake_urlopen)
    provider = GeminiProvider("gem-key", "gemini-test")
    provider.complete_conversation(
        (
            ProviderMessage("user", "inspect"),
            ProviderMessage(
                "assistant",
                "checking",
                tool_calls=(ToolCall("c1", "read_file", {"path": "a.py"}),),
            ),
            ProviderMessage("tool", "file content", tool_call_id="c1", tool_name="read_file"),
        )
    )
    contents = captured["body"]["contents"]
    assert [item["role"] for item in contents] == ["user", "model", "user"]
    assert contents[0]["parts"] == [{"text": "inspect"}]
    assert contents[1]["parts"] == [
        {"text": "checking"},
        {"functionCall": {"name": "read_file", "args": {"path": "a.py"}}},
    ]
    assert contents[2]["parts"] == [
        {"functionResponse": {"name": "read_file", "response": {"output": "file content"}}}
    ]


def test_gemini_provider_parses_text_and_function_call(monkeypatch) -> None:
    captured = {}

    def fake_urlopen(req, timeout):
        captured["url"] = req.full_url
        captured["headers"] = {k.lower(): v for k, v in req.header_items()}
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return FakeResponse(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "hi"},
                                {"functionCall": {"name": "read_file", "args": {"path": "a.py"}}},
                            ]
                        },
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {"totalTokenCount": 21},
            }
        )

    monkeypatch.setattr("agi_coding_agent.provider.request.urlopen", fake_urlopen)
    schema = {
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
    }
    provider = GeminiProvider(
        "gem-key",
        "gemini-test",
        tools=(ToolSpec("read_file", "read", "read", parameters=schema),),
    )
    result = provider.complete(Task("inspect", "."), "")
    assert result.text == "hi"
    assert result.tokens_used == 21
    assert result.done is False
    assert result.tool_calls[0].name == "read_file"
    assert result.tool_calls[0].arguments == {"path": "a.py"}
    assert captured["headers"]["x-goog-api-key"] == "gem-key"
    assert captured["url"].endswith("/models/gemini-test:generateContent")
    assert captured["body"]["tools"][0]["functionDeclarations"][0]["name"] == "read_file"
    assert captured["body"]["tools"][0]["functionDeclarations"][0]["parameters"] == schema
