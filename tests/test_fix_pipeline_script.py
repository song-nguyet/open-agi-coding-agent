from pathlib import Path


def test_run_fix_pipeline_builds_context_from_memory_and_index(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    import sys

    from agi_coding_agent.memory import MemoryStore, new_memory
    from scripts import run_fix_pipeline

    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "a.py").write_text("print('alpha')\n", encoding="utf-8")
    memory_file = tmp_path / "memory.jsonl"
    store = MemoryStore(memory_file)
    store.add(new_memory("Run tests before finishing", "repo:README", approved=True))
    seen: dict[str, object] = {}

    class FakePreview:
        def fingerprint(self) -> str:
            return "fp"

    class FakeVerified:
        attempts: tuple[object, ...] = ()

    class FakeResult:
        status = "passed"
        preview = FakePreview()
        changed_files: tuple[tuple[str, str], ...] = ()
        verified = FakeVerified()

        def write(self, path: Path) -> None:
            path.write_text("{}", encoding="utf-8")

    class FakePipeline:
        def __init__(self, **kwargs) -> None:
            seen.update(kwargs)

        def run(self) -> FakeResult:
            return FakeResult()

    monkeypatch.setattr(run_fix_pipeline, "DraftFixPipeline", FakePipeline)
    monkeypatch.setattr(
        run_fix_pipeline, "create_provider_from_env", lambda *args, **kwargs: object()
    )
    output = tmp_path / "result.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_fix_pipeline.py",
            "owner/repo",
            "1",
            "Fix",
            "branch",
            "--workspace",
            str(workspace),
            "--memory-file",
            str(memory_file),
            "--build-index",
            "--no-extended-tools",
            "--output",
            str(output),
        ],
    )
    assert run_fix_pipeline.main() == 0
    provider = seen["context_provider"]
    assert callable(provider)
    text = provider("Run tests")
    assert "Run tests before finishing" in text
    assert "Workspace files" in text
    assert "a.py" in text
    assert output.read_text(encoding="utf-8") == "{}"
    assert seen["extended_tools"] is False
    assert "status=passed" in capsys.readouterr().out
