from pathlib import Path

import pytest


def test_build_repo_index_script_validates_deny_patterns(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    import sys

    from scripts import build_repo_index

    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "app.py").write_text("value = 1\n", encoding="utf-8")
    (workspace / "secret.py").write_text("value = 2\n", encoding="utf-8")
    output = tmp_path / "index.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "build_repo_index.py",
            "--workspace",
            str(workspace),
            "--output",
            str(output),
            "--query",
            "value",
            "--deny-path",
            " secret* ",
        ],
    )
    assert build_repo_index.main() == 0
    assert "app.py" in output.read_text(encoding="utf-8")
    assert "secret.py" not in output.read_text(encoding="utf-8")
    captured = capsys.readouterr()
    assert "secret.py" not in captured.out
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "build_repo_index.py",
            "--workspace",
            str(workspace),
            "--output",
            str(output),
            "--deny-path",
            "../escape",
        ],
    )
    with pytest.raises(ValueError):
        build_repo_index.main()
