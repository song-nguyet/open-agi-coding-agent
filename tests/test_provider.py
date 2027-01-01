import json

import pytest

from agi_coding_agent.models import Task
from agi_coding_agent.provider import OpenAICompatibleProvider, ProviderError
from agi_coding_agent.registry import ToolSpec


class FakeHTTPResponse:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_openai_provider_parses_tool_calls_and_usage(monkeypatch) -> None:
    captured = {}

    def fake_urlopen(req, timeout):
        captured["url"] = req.full_url
        captured["headers"] = dict(req.header_items())
        captured["body"] = json.loads(req.data.decode("utf-8"))
        captured["timeout"] = timeout
        return FakeHTTPResponse(
            {
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call-1",
                                    "function": {
                                        "name": "read_file",
                                        "arguments": '{"path": "README.md"}',
                                    },
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {"total_tokens": 17},
            }
        )

    monkeypatch.setattr("agi_coding_agent.provider.request.urlopen", fake_urlopen)
    schema = {
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
    }
    provider = OpenAICompatibleProvider(
        "https://model.example/v1",
        "test-model",
        api_key="sk-secret",
        timeout_seconds=5,
        tools=(ToolSpec("read_file", "read", "Read a file", parameters=schema),),
    )
    response = provider.complete(Task("Inspect repo", "."), "previous observation")
    assert response.text == ""
    assert response.tokens_used == 17
    assert response.done is False
    assert response.tool_calls[0].name == "read_file"
    assert response.tool_calls[0].arguments == {"path": "README.md"}
    assert captured["url"] == "https://model.example/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer sk-secret"
    assert captured["body"]["tools"][0]["function"]["name"] == "read_file"
    assert captured["body"]["tools"][0]["function"]["parameters"] == schema
    assert "previous observation" in captured["body"]["messages"][1]["content"]


def test_openai_provider_serializes_conversation_messages(monkeypatch) -> None:
    from agi_coding_agent.provider import ProviderMessage
    from agi_coding_agent.registry import ToolCall

    captured = {}

    def fake_urlopen(req, timeout):
        del timeout
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return FakeHTTPResponse(
            {
                "choices": [{"message": {"content": "done"}, "finish_reason": "stop"}],
                "usage": {"total_tokens": 1},
            }
        )

    monkeypatch.setattr("agi_coding_agent.provider.request.urlopen", fake_urlopen)
    provider = OpenAICompatibleProvider("http://localhost:8000/v1", "m")
    response = provider.complete_conversation(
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
    assert response.done is True
    messages = captured["body"]["messages"]
    assert [message["role"] for message in messages] == ["system", "user", "assistant", "tool"]
    assert messages[1]["content"] == "inspect"
    assert messages[2]["content"] == "checking"
    tool_call = messages[2]["tool_calls"][0]
    assert tool_call["id"] == "c1"
    assert tool_call["type"] == "function"
    assert tool_call["function"]["name"] == "read_file"
    assert json.loads(tool_call["function"]["arguments"]) == {"path": "a.py"}
    assert messages[3] == {"role": "tool", "tool_call_id": "c1", "content": "file content"}


def test_openai_provider_stop_response_is_done(monkeypatch) -> None:
    monkeypatch.setattr(
        "agi_coding_agent.provider.request.urlopen",
        lambda req, timeout: FakeHTTPResponse(
            {
                "choices": [{"message": {"content": "done"}, "finish_reason": "stop"}],
                "usage": {"total_tokens": 3},
            }
        ),
    )
    response = OpenAICompatibleProvider("http://localhost:8000/v1", "m").complete(Task("x", "."), "")
    assert response.text == "done"
    assert response.done is True
    assert response.tool_calls == ()


def test_openai_provider_errors_do_not_leak_api_key(monkeypatch) -> None:
    def fail(req, timeout):
        raise OSError("connection reset")

    monkeypatch.setattr("agi_coding_agent.provider.request.urlopen", fail)
    provider = OpenAICompatibleProvider("http://localhost:8000/v1", "m", api_key="sk-secret", max_retries=1)
    with pytest.raises(ProviderError) as exc_info:
        provider.complete(Task("x", "."), "")
    assert "sk-secret" not in str(exc_info.value)


@pytest.mark.parametrize(
    ("base_url", "model"),
    (("ftp://x", "m"), ("http://x", ""), ("http://x/", "m")),
)
def test_openai_provider_validates_configuration(base_url: str, model: str) -> None:
    if base_url == "http://x/":
        with pytest.raises(ValueError):
            OpenAICompatibleProvider(base_url, model, timeout_seconds=0)
    else:
        with pytest.raises(ValueError):
            OpenAICompatibleProvider(base_url, model)


def test_provider_rejects_oversized_response_body(monkeypatch) -> None:
    from agi_coding_agent import provider as provider_module

    class OversizedResponse:
        def read(self, size: int = -1) -> bytes:
            if size is None or size < 0:
                return json.dumps(
                    {
                        "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                        "usage": {"total_tokens": 1},
                    }
                ).encode("utf-8")
            return b"x" * size

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(provider_module, "MAX_PROVIDER_RESPONSE_BYTES", 10)
    monkeypatch.setattr(
        "agi_coding_agent.provider.request.urlopen",
        lambda req, timeout: OversizedResponse(),
    )
    provider = OpenAICompatibleProvider("http://localhost:8000/v1", "m")
    with pytest.raises(ProviderError) as exc_info:
        provider.complete(Task("x", "."), "")
    assert "size limit" in str(exc_info.value)
