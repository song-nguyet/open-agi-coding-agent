from pathlib import Path


def test_run_verified_task_default_checkpoints_dir_is_outside_workspace(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    import sys

    from scripts import run_verified_task

    workspace = tmp_path / "ws"
    workspace.mkdir()
    seen: dict[str, object] = {}

    class FakeResult:
        status = "passed"
        restored = False
        attempts: tuple[object, ...] = ()

        def write(self, path: Path) -> None:
            path.write_text("{}", encoding="utf-8")

    class FakeRunner:
        def __init__(self, **kwargs) -> None:
            seen.update(kwargs)

        def run(self, prompt: str) -> FakeResult:
            assert prompt == "do work"
            return FakeResult()

    monkeypatch.chdir(workspace)
    monkeypatch.setattr(run_verified_task, "VerifiedCodingRunner", FakeRunner)
    monkeypatch.setattr(run_verified_task, "create_provider_from_env", lambda *args, **kwargs: object())
    output = tmp_path / "result.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_verified_task.py",
            "do work",
            "--workspace",
            ".",
            "--no-extended-tools",
            "--output",
            str(output),
        ],
    )
    assert run_verified_task.main() == 0
    checkpoints_dir = Path(str(seen["checkpoints_dir"])).resolve()
    workspace_resolved = workspace.resolve()
    assert checkpoints_dir != workspace_resolved
    assert workspace_resolved not in checkpoints_dir.parents
    assert seen["extended_tools"] is False
    capsys.readouterr()


def test_run_verified_task_scan_flags_build_context_provider(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    import sys

    from scripts import run_verified_task

    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "leak.txt").write_text("ghp_" + "H" * 30 + "\n", encoding="utf-8")
    seen: dict[str, object] = {}

    class FakeResult:
        status = "passed"
        restored = False
        attempts: tuple[object, ...] = ()

        def write(self, path: Path) -> None:
            path.write_text("{}", encoding="utf-8")

    class FakeRunner:
        def __init__(self, **kwargs) -> None:
            seen.update(kwargs)

        def run(self, prompt: str) -> FakeResult:
            del prompt
            return FakeResult()

    monkeypatch.setattr(run_verified_task, "VerifiedCodingRunner", FakeRunner)
    monkeypatch.setattr(
        run_verified_task, "create_provider_from_env", lambda *args, **kwargs: object()
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_verified_task.py",
            "do work",
            "--workspace",
            str(workspace),
            "--scan-secrets",
            "--output",
            str(tmp_path / "result.json"),
        ],
    )
    assert run_verified_task.main() == 0
    context_provider = seen["context_provider"]
    assert callable(context_provider)
    context_provider("inspect workspace")
    out = capsys.readouterr()
    assert "secret token github_token" in out.err
