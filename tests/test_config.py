import pytest

from agi_coding_agent.config import ConfigurationError, Settings


def test_defaults_are_offline_and_bounded() -> None:
    settings = Settings.from_env({})
    assert settings.provider == "none"
    assert settings.max_steps == 8
    assert settings.timeout_seconds == 120


def test_invalid_budget_is_rejected() -> None:
    with pytest.raises(ConfigurationError):
        Settings.from_env({"AGI_MAX_STEPS": "0"})


def test_redacted_settings_do_not_include_unknown_secrets() -> None:
    settings = Settings.from_env({"AGI_MODEL_PROVIDER": "local", "API_KEY": "secret"})
    assert "secret" not in str(settings.redacted())


def test_max_tokens_setting_is_bounded() -> None:
    settings = Settings.from_env({"AGI_MAX_TOKENS": "2048"})
    assert settings.max_tokens == 2048
    assert settings.redacted()["max_tokens"] == 2048
    with pytest.raises(ConfigurationError):
        Settings.from_env({"AGI_MAX_TOKENS": "0"})


def test_cost_and_context_settings_from_env() -> None:
    settings = Settings.from_env(
        {
            "AGI_MAX_CONTEXT_CHARS": "800",
            "AGI_MAX_COST_USD": "0.5",
            "AGI_PRICE_INPUT_PER_MILLION": "1",
            "AGI_PRICE_OUTPUT_PER_MILLION": "2",
        }
    )
    assert settings.max_context_chars == 800
    assert settings.max_cost_usd == 0.5
    assert settings.price_input_per_million == 1.0
    assert settings.price_output_per_million == 2.0
    redacted = settings.redacted()
    assert redacted["max_context_chars"] == 800
    assert redacted["max_cost_usd"] == 0.5
    for env in (
        {"AGI_MAX_CONTEXT_CHARS": "0"},
        {"AGI_MAX_COST_USD": "-1"},
        {"AGI_PRICE_INPUT_PER_MILLION": "nan"},
        {"AGI_MAX_COST_USD": "1"},
    ):
        with pytest.raises(ConfigurationError):
            Settings.from_env(env)
