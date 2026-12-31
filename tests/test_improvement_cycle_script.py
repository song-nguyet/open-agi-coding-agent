import json
from pathlib import Path


def test_run_improvement_cycle_builds_context_for_both_solvers(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    import sys

    from agi_coding_agent.memory import MemoryStore, new_memory
    from scripts import run_improvement_cycle

    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "app.py").write_text("alpha = 1\n", encoding="utf-8")
    memory_file = tmp_path / "memory.jsonl"
    store = MemoryStore(memory_file)
    store.add(new_memory("Use ruff before pytest", "repo:README", approved=True))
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
    trajectory = tmp_path / "trajectory.jsonl"
    trajectory.write_text("", encoding="utf-8")
    trace = tmp_path / "trace.jsonl"
    seen_solver_kwargs: list[dict[str, object]] = []
    seen_cycle: dict[str, object] = {}

    class FakeResult:
        status = "rejected"
        reason = "insufficient_delta"
        fingerprint = None
        promoted_path = None

        def write(self, path: Path) -> None:
            path.write_text("{}", encoding="utf-8")

    class FakeCycle:
        def __init__(self, *args, **kwargs) -> None:
            seen_cycle["args"] = args
            seen_cycle["kwargs"] = kwargs

        def run(self, **kwargs):
            seen_cycle["run"] = kwargs
            return FakeResult()

    def fake_agent_solver(provider, **kwargs):
        seen_solver_kwargs.append(kwargs)
        return lambda task, workspace: None

    monkeypatch.setattr(run_improvement_cycle, "ImprovementCycle", FakeCycle)
    monkeypatch.setattr(
        run_improvement_cycle,
        "create_provider_from_env",
        lambda *args, **kwargs: object(),
    )
    monkeypatch.setattr(run_improvement_cycle, "agent_solver", fake_agent_solver)
    output = tmp_path / "result.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_improvement_cycle.py",
            "--trajectory",
            str(trajectory),
            "--baseline-provider",
            "none",
            "--candidate-provider",
            "none",
            "--memory-file",
            str(memory_file),
            "--skills-dir",
            str(skills_dir),
            "--build-index",
            "--context-workspace",
            str(workspace),
            "--trace",
            str(trace),
            "--output",
            str(output),
        ],
    )
    assert run_improvement_cycle.main() == 0
    assert len(seen_solver_kwargs) == 2
    for kwargs in seen_solver_kwargs:
        provider = kwargs["context_provider"]
        assert callable(provider)
        text = provider("Fix app with ruff pytest")
        assert "Use ruff before pytest" in text
        assert "python-ruff" in text
        assert "Workspace files" in text
        assert "app.py" in text
        sink = kwargs["sink"]
        assert sink.path == trace
    assert output.read_text(encoding="utf-8") == "{}"
    capsys.readouterr()
