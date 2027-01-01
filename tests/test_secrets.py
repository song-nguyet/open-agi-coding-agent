import json

import pytest

from agi_coding_agent.secrets import SecretFinding, SecretScanner, redact_secrets


def test_secret_scanner_detects_tokens_and_redacts_excerpts() -> None:
    fake_openai = "sk-" + "A" * 24
    fake_github = "ghp_" + "B" * 30
    fake_aws = "AKIA" + "C" * 16
    text = f"ok line\nopenai={fake_openai}\ngithub {fake_github}\naws {fake_aws}\n-----BEGIN RSA PRIVATE KEY-----\n"
    findings = SecretScanner().scan(text)
    kinds = {finding.kind for finding in findings}
    assert {"api_key", "github_token", "aws_access_key", "private_key"} <= kinds
    assert all(isinstance(finding, SecretFinding) for finding in findings)
    assert [finding.line for finding in findings] == sorted(finding.line for finding in findings)
    dumped = json.dumps([finding.to_dict() for finding in findings])
    assert fake_openai not in dumped
    assert fake_github not in dumped
    assert fake_aws not in dumped
    assert "[REDACTED]" in dumped
    assert SecretScanner().scan("nothing here") == ()
    with pytest.raises(ValueError):
        SecretScanner().scan("x", max_findings=0)


def test_secret_scanner_detects_generic_key_value_secrets() -> None:
    findings = SecretScanner().scan('api_key = "plain-secret-value"\npassword: hunter2\n')
    kinds = [finding.kind for finding in findings]
    assert "key_value" in kinds
    dumped = json.dumps([finding.to_dict() for finding in findings])
    assert "plain-secret-value" not in dumped
    assert "hunter2" not in dumped
    assert SecretScanner().scan("api_key=[REDACTED]\ntoken: [REDACTED]\n") == ()


def test_redact_secrets_and_tracing_redaction() -> None:
    from agi_coding_agent.tracing import redact

    fake = "sk-" + "Z" * 24
    cleaned = redact_secrets(f"use {fake} token=hidden")
    assert fake not in cleaned
    assert "hidden" not in cleaned
    assert "[REDACTED]" in cleaned
    assert fake not in redact(f"key {fake}")
    assert len(redact_secrets("x" * 100, limit=10)) == 10


def test_cli_scan_secrets(tmp_path, capsys) -> None:
    from agi_coding_agent.cli import main

    secret_file = tmp_path / "leak.txt"
    secret_file.write_text("ghp_" + "D" * 30 + "\n", encoding="utf-8")
    assert main(["scan-secrets", str(secret_file), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["findings"][0]["kind"] == "github_token"
    assert "D" * 30 not in json.dumps(payload)
    clean = tmp_path / "clean.txt"
    clean.write_text("hello\n", encoding="utf-8")
    assert main(["scan-secrets", str(clean)]) == 0
    assert "no secrets" in capsys.readouterr().out
    assert main(["scan-secrets", str(tmp_path / "missing.txt")]) == 2
    assert "error:" in capsys.readouterr().err


def test_context_assembler_and_cli_can_scan_secrets(tmp_path, capsys) -> None:
    from agi_coding_agent.cli import main
    from agi_coding_agent.context import ContextAssembler

    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "leak.txt").write_text("ghp_" + "F" * 30 + "\n", encoding="utf-8")
    packet = ContextAssembler(scan_for_secrets=True).build("read leak", ws)
    assert packet.secret_findings
    assert packet.secret_findings[0].kind == "github_token"
    assert "F" * 30 not in json.dumps(packet.to_dict())
    assert ContextAssembler().build("read leak", ws).secret_findings == ()
    assert (
        main(
            [
                "context",
                "read leak",
                "--workspace",
                str(ws),
                "--scan-secrets",
                "--json",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["secret_findings"]


def test_cli_run_warns_on_secret_context(tmp_path, capsys) -> None:
    from agi_coding_agent.cli import main

    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "leak.txt").write_text("ghp_" + "G" * 30 + "\n", encoding="utf-8")
    assert main(["run", "read leak", "--workspace", str(ws), "--scan-secrets", "--json"]) == 0
    captured = capsys.readouterr()
    assert "warning: secret token github_token" in captured.err
    assert "G" * 30 not in captured.err
    payload = json.loads(captured.out)
    assert payload["status"] == "completed"


def test_secret_scanner_detects_bearer_and_connection_strings() -> None:
    text = (
        "Authorization: Bearer abcdefghijklmnop12345\n"
        "postgres://user:supersecret@db.example:5432/app\n"
    )
    findings = SecretScanner().scan(text)
    kinds = {finding.kind for finding in findings}
    assert "bearer_token" in kinds
    assert "connection_string" in kinds
    dumped = json.dumps([finding.to_dict() for finding in findings])
    assert "abcdefghijklmnop12345" not in dumped
    assert "supersecret" not in dumped
    cleaned = redact_secrets(text)
    assert "abcdefghijklmnop12345" not in cleaned
    assert "supersecret" not in cleaned
