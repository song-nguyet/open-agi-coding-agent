import json

from agi_coding_agent.cli import main


def test_cli_json_plan(capsys, workspace) -> None:
    exit_code = main(["plan", "Fix bug", "--workspace", str(workspace), "--json"])
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "planned"


def test_cli_run_json(capsys, workspace) -> None:
    exit_code = main(["run", "Plan a safe change", "--workspace", str(workspace), "--json"])
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "completed"


def test_draft_preview_command_is_offline(capsys) -> None:
    exit_code = main(["draft-preview", "song-nguyet/repo", "12", "Fix issue", "agent/fix", "--body", "details"])
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["draft"] is True
    assert payload["fingerprint"]


def test_cli_rejects_empty_prompt(capsys, workspace) -> None:
    exit_code = main(["plan", "", "--workspace", str(workspace)])
    assert exit_code == 2
    assert "error:" in capsys.readouterr().err


def test_cli_openai_provider_is_configurable_without_network(capsys, workspace, monkeypatch) -> None:
    seen = {}

    class FakeProvider:
        def __init__(self, base_url: str, model: str, api_key: str = "", **kwargs) -> None:
            seen["base_url"] = base_url
            seen["model"] = model

        def complete(self, task, context):
            from agi_coding_agent.provider import ProviderResponse

            return ProviderResponse("ok", tokens_used=1, done=True)

    monkeypatch.setattr("agi_coding_agent.provider.OpenAICompatibleProvider", FakeProvider)
    monkeypatch.setenv("AGI_MODEL_PROVIDER", "openai-compatible")
    monkeypatch.setenv("AGI_MODEL_BASE_URL", "http://localhost:8000/v1")
    monkeypatch.setenv("AGI_MODEL_NAME", "local-model")
    exit_code = main(["run", "Do work", "--workspace", str(workspace), "--json"])
    assert exit_code == 0
    assert seen == {"base_url": "http://localhost:8000/v1", "model": "local-model"}
    assert json.loads(capsys.readouterr().out)["status"] == "completed"


def test_cli_rejects_unknown_provider(capsys, workspace, monkeypatch) -> None:
    monkeypatch.setenv("AGI_MODEL_PROVIDER", "unknown")
    exit_code = main(["run", "Do work", "--workspace", str(workspace)])
    assert exit_code == 2
    assert "unsupported provider" in capsys.readouterr().err
