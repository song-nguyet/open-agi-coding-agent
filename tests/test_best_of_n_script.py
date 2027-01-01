from pathlib import Path


def test_run_best_of_n_builds_context_provider(tmp_path: Path, monkeypatch, capsys) -> None:
    import json
    import sys

    from agi_coding_agent.memory import MemoryStore, new_memory
    from scripts import run_best_of_n

    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "app.py").write_text("alpha = 1\n", encoding="utf-8")
    (workspace / "secret.py").write_text("alpha = 2\n", encoding="utf-8")
    memory_file = tmp_path / "memory.jsonl"
    store = MemoryStore(memory_file)
    store.add(new_memory("Run ruff before pytest", "repo:README", approved=True))
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    (skills_dir / "ruff.json").write_text(
        json.dumps(
            {
                "skill_id": "python-ruff",
                "version": "1.0.0",
                "summary": "Run ruff lint checks",
                "inputs": ["workspace"],
                "outputs": ["report"],
                "permissions": ["workspace-read"],
                "evaluation_refs": ["eval:001"],
            }
        ),
        encoding="utf-8",
    )
    seen: dict[str, object] = {}

    class FakeResult:
        status = "passed"
        samples: tuple[object, ...] = ()
        selected_sample = 1
        restored = False

        def write(self, path: Path) -> None:
            path.write_text("{}", encoding="utf-8")

    class FakeRunner:
        def __init__(self, **kwargs) -> None:
            seen.update(kwargs)

        def run(self, prompt: str) -> FakeResult:
            assert "Fix app" in prompt
            return FakeResult()

    monkeypatch.setattr(run_best_of_n, "BestOfNRunner", FakeRunner)
    monkeypatch.setattr(
        run_best_of_n, "create_provider_from_env", lambda *args, **kwargs: object()
    )
    output = tmp_path / "result.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_best_of_n.py",
            "Fix app",
            "--workspace",
            str(workspace),
            "--memory-file",
            str(memory_file),
            "--skills-dir",
            str(skills_dir),
            "--build-index",
            "--deny-path",
            " secret* ",
            "--no-extended-tools",
            "--output",
            str(output),
        ],
    )
    assert run_best_of_n.main() == 0
    context_provider = seen["context_provider"]
    assert callable(context_provider)
    text = context_provider("Fix app with ruff pytest")
    assert "Run ruff before pytest" in text
    assert "python-ruff" in text
    assert "Skills:" in text
    assert "Workspace files" in text
    assert "app.py" in text
    assert "secret.py" not in text
    assert output.read_text(encoding="utf-8") == "{}"
    assert seen["policy"].denied_paths == ("secret*",)
    assert seen["extended_tools"] is False
    capsys.readouterr()


def test_run_best_of_n_scan_flags_work_without_context_sources(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    import sys

    from scripts import run_best_of_n

    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "leak.txt").write_text("ghp_" + "G" * 30 + "\n", encoding="utf-8")
    seen: dict[str, object] = {}

    class FakeResult:
        status = "passed"
        samples: tuple[object, ...] = ()
        selected_sample = 1
        restored = False

        def write(self, path: Path) -> None:
            path.write_text("{}", encoding="utf-8")

    class FakeRunner:
        def __init__(self, **kwargs) -> None:
            seen.update(kwargs)

        def run(self, prompt: str) -> FakeResult:
            del prompt
            return FakeResult()

    monkeypatch.setattr(run_best_of_n, "BestOfNRunner", FakeRunner)
    monkeypatch.setattr(
        run_best_of_n, "create_provider_from_env", lambda *args, **kwargs: object()
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_best_of_n.py",
            "inspect workspace",
            "--workspace",
            str(workspace),
            "--scan-secrets",
            "--output",
            str(tmp_path / "result.json"),
        ],
    )
    assert run_best_of_n.main() == 0
    context_provider = seen["context_provider"]
    assert callable(context_provider)
    context_provider("inspect workspace")
    out = capsys.readouterr()
    assert "secret token github_token" in out.err
