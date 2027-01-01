import json
from pathlib import Path

import pytest

from agi_coding_agent.imports import ImportEdge, ImportGraph, ImportGraphError


def _workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    (ws / "pkg").mkdir(parents=True, exist_ok=True)
    (ws / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (ws / "pkg" / "a.py").write_text(
        "import os\nfrom pkg.b import helper\nfrom . import b\n", encoding="utf-8"
    )
    (ws / "pkg" / "b.py").write_text("import json\nfrom pkg.c import helper\n", encoding="utf-8")
    (ws / "pkg" / "c.py").write_text("from pkg.a import helper\n", encoding="utf-8")
    (ws / "app.py").write_text("from pkg.c import helper\n", encoding="utf-8")
    (ws / "bad.py").write_text("import broken(\n", encoding="utf-8")
    return ws


def test_import_graph_resolves_internal_and_external_edges(tmp_path: Path) -> None:
    graph = ImportGraph.build(_workspace(tmp_path))
    assert graph.edges
    assert all(isinstance(edge, ImportEdge) for edge in graph.edges)
    a_edges = graph.imports_of("pkg/a.py")
    assert any(edge.module == "os" and edge.internal is False for edge in a_edges)
    assert any(
        edge.module == "pkg.b" and edge.target_path == "pkg/b.py" and "helper" in edge.names
        for edge in a_edges
    )
    assert any(
        edge.module == "pkg.b" and edge.target_path == "pkg/b.py" and edge.relative
        for edge in a_edges
    )
    assert [edge.source_path for edge in graph.imported_by("pkg/b.py")] == [
        "pkg/a.py",
        "pkg/a.py",
    ]
    assert all(edge.source_path != "bad.py" for edge in graph.edges)
    assert [edge.line for edge in a_edges] == [1, 2, 3]


def test_import_graph_cycle_detection_and_queries(tmp_path: Path) -> None:
    graph = ImportGraph.build(_workspace(tmp_path))
    cycles = graph.cycles()
    assert cycles
    flat = {node for cycle in cycles for node in cycle}
    assert {"pkg/a.py", "pkg/c.py"} <= flat
    assert any(cycle[0] == cycle[-1] for cycle in cycles)
    assert graph.edges == ImportGraph.build(_workspace(tmp_path)).edges
    with pytest.raises(ImportGraphError):
        ImportGraph.build(tmp_path / "missing")
    with pytest.raises(ImportGraphError):
        ImportGraph.build(_workspace(tmp_path), max_files=0)


def test_import_graph_save_load_and_cli(tmp_path, capsys) -> None:
    from agi_coding_agent.cli import main

    ws = _workspace(tmp_path)
    graph = ImportGraph.build(ws)
    out = tmp_path / "graph.json"
    graph.save(out)
    loaded = ImportGraph.load(out)
    assert loaded == graph
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    payload["schema_version"] = 2
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ImportGraphError):
        ImportGraph.load(bad)

    assert main(["imports", str(ws), "--json"]) == 0
    edges = json.loads(capsys.readouterr().out)
    assert any(item["source_path"] == "pkg/a.py" for item in edges)
    assert main(["imports", str(ws), "--cycles", "--json"]) == 0
    cycles = json.loads(capsys.readouterr().out)
    assert cycles
    assert main(["imports", str(ws)]) == 0
    assert "pkg/a.py" in capsys.readouterr().out
    assert main(["imports", str(tmp_path / "missing")]) == 2
    assert "error:" in capsys.readouterr().err


def test_find_imports_tool_in_extended_registry(tmp_path) -> None:
    from agi_coding_agent.coding_tools import workspace_registry
    from agi_coding_agent.policy import Policy
    from agi_coding_agent.registry import ToolCall
    from agi_coding_agent.tools import WorkspaceTools

    ws = _workspace(tmp_path)
    registry = workspace_registry(WorkspaceTools(ws), extended=True)
    result = registry.invoke(
        ToolCall("i1", "find_imports", {"path": "pkg/a.py"}), Policy()
    )
    assert result.ok is True
    assert "pkg/a.py:2 -> pkg/b.py" in result.output
    cycles = registry.invoke(ToolCall("i2", "find_imports", {"cycles": True}), Policy())
    assert cycles.ok is True
    assert " -> " in cycles.output
    assert registry.invoke(ToolCall("i3", "find_imports", {"cycles": "yes"}), Policy()).ok is False
    assert registry.invoke(ToolCall("i4", "find_imports", {"path": 1}), Policy()).ok is False


def test_cli_imports_can_save_graph(tmp_path, capsys) -> None:
    from agi_coding_agent.cli import main

    ws = _workspace(tmp_path)
    out = tmp_path / "imports.json"
    assert main(["imports", str(ws), "--output", str(out)]) == 0
    capsys.readouterr()
    assert ImportGraph.load(out) == ImportGraph.build(ws)


def test_import_graph_load_rejects_symlink_and_oversized_file(
    tmp_path: Path, monkeypatch
) -> None:
    from agi_coding_agent import imports as imports_module

    ws = _workspace(tmp_path)
    path = tmp_path / "graph.json"
    ImportGraph.build(ws).save(path)
    link = tmp_path / "link.json"
    link.symlink_to(path)
    with pytest.raises(ImportGraphError):
        ImportGraph.load(link)
    monkeypatch.setattr(imports_module, "MAX_IMPORT_GRAPH_BYTES", 10)
    with pytest.raises(ImportGraphError):
        ImportGraph.load(path)
