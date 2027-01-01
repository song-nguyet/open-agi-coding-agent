import pytest

from agi_coding_agent.models import Task
from agi_coding_agent.provider import (
    ProviderError,
    ProviderMessage,
    ProviderResponse,
    create_provider_from_env,
)
from agi_coding_agent.routing import RetryProvider


class FlakyProvider:
    def __init__(self, failures: int, exc_factory=lambda: ProviderError("api_key=sk-secret boom")) -> None:
        self.failures = failures
        self.calls = 0
        self.exc_factory = exc_factory

    def complete(self, task, context):
        self.calls += 1
        if self.calls <= self.failures:
            raise self.exc_factory()
        return ProviderResponse("ok", tokens_used=1, done=True)


class FlakyConversationProvider(FlakyProvider):
    def complete(self, task, context):
        raise AssertionError("complete not used")

    def complete_conversation(self, messages):
        self.calls += 1
        if self.calls <= self.failures:
            raise self.exc_factory()
        return ProviderResponse("conv-ok", tokens_used=1, done=True)


def test_retry_provider_retries_transient_failure_with_bounded_backoff() -> None:
    sleeps: list[float] = []
    provider = FlakyProvider(failures=2)
    retry = RetryProvider(
        provider,
        max_attempts=3,
        base_delay_seconds=0.5,
        max_delay_seconds=0.75,
        sleep=sleeps.append,
    )
    response = retry.complete(Task("x", "."), "")
    assert response.text == "ok"
    assert provider.calls == 3
    assert sleeps == [0.5, 0.75]


def test_retry_provider_exhausts_and_sanitizes_error() -> None:
    sleeps: list[float] = []
    provider = FlakyProvider(failures=5)
    retry = RetryProvider(provider, max_attempts=3, base_delay_seconds=0.1, sleep=sleeps.append)
    with pytest.raises(ProviderError) as exc_info:
        retry.complete(Task("x", "."), "")
    assert provider.calls == 3
    assert sleeps == [0.1, 0.2]
    text = str(exc_info.value)
    assert "ProviderError" in text
    assert "sk-secret" not in text


def test_retry_provider_does_not_retry_non_transient_errors() -> None:
    provider = FlakyProvider(failures=5, exc_factory=lambda: ValueError("bad request"))
    retry = RetryProvider(provider, max_attempts=3, base_delay_seconds=0.0, sleep=lambda d: None)
    with pytest.raises(ValueError):
        retry.complete(Task("x", "."), "")
    assert provider.calls == 1


def test_retry_provider_supports_structured_conversations() -> None:
    provider = FlakyConversationProvider(failures=1)
    retry = RetryProvider(provider, max_attempts=2, base_delay_seconds=0.0, sleep=lambda d: None)
    response = retry.complete_conversation((ProviderMessage("user", "hi"),))
    assert response.text == "conv-ok"
    assert provider.calls == 2


def test_retry_provider_forwards_advertised_tools(tmp_path) -> None:
    from agi_coding_agent.coding_tools import advertise_tool_specs, workspace_registry
    from agi_coding_agent.tools import WorkspaceTools

    class ToolAwareProvider(FlakyProvider):
        def __init__(self) -> None:
            super().__init__(0)
            self.tools: tuple[object, ...] = ()

    inner = ToolAwareProvider()
    retry = RetryProvider(inner, max_attempts=2, base_delay_seconds=0.0, sleep=lambda d: None)
    advertise_tool_specs(retry, workspace_registry(WorkspaceTools(tmp_path)))
    assert [spec.name for spec in inner.tools] == [
        "read_file",
        "write_file",
        "search_files",
        "replace_in_file",
        "run_shell",
    ]
    assert [spec.name for spec in retry.tools] == [
        "read_file",
        "write_file",
        "search_files",
        "replace_in_file",
        "run_shell",
    ]


def test_retry_provider_validation() -> None:
    provider = FlakyProvider(0)
    with pytest.raises(ValueError):
        RetryProvider(provider, max_attempts=0)
    with pytest.raises(ValueError):
        RetryProvider(provider, base_delay_seconds=-1)
    with pytest.raises(ValueError):
        RetryProvider(provider, base_delay_seconds=2, max_delay_seconds=1)


def test_factory_wraps_with_retries_from_env() -> None:
    provider = create_provider_from_env(
        "openai-compatible",
        {
            "AGI_MODEL_NAME": "m",
            "AGI_MODEL_BASE_URL": "http://localhost:8000/v1",
            "AGI_MODEL_RETRIES": "2",
        },
    )
    assert isinstance(provider, RetryProvider)
    assert provider.max_attempts == 3
    plain = create_provider_from_env(
        "openai-compatible",
        {"AGI_MODEL_NAME": "m", "AGI_MODEL_BASE_URL": "http://localhost:8000/v1"},
    )
    assert not isinstance(plain, RetryProvider)
    with pytest.raises(ValueError):
        create_provider_from_env(
            "openai-compatible",
            {
                "AGI_MODEL_NAME": "m",
                "AGI_MODEL_BASE_URL": "http://localhost:8000/v1",
                "AGI_MODEL_RETRIES": "99",
            },
        )


def test_retry_provider_rejects_nonfinite_delay_bounds() -> None:
    provider = FlakyProvider(0)
    for bad in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError):
            RetryProvider(provider, base_delay_seconds=bad)
        with pytest.raises(ValueError):
            RetryProvider(
                provider,
                base_delay_seconds=0.1,
                max_delay_seconds=bad,
            )
