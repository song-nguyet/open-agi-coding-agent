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
