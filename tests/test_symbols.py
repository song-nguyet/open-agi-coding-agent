import json
from pathlib import Path

import pytest

from agi_coding_agent.symbols import (
    Symbol,
    SymbolIndex,
    SymbolIndexError,
)


def _workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    (ws / "pkg").mkdir(parents=True, exist_ok=True)
    (ws / "pkg" / "mod.py").write_text(
        "class Worker:\n"
        "    def run(self, value: int) -> int:\n"
        "        return value\n"
        "\n"
        "    async def fetch(self):\n"
        "        pass\n"
        "\n"
        "def helper(x):\n"
        "    def nested(y):\n"
        "        return y\n"
        "    return nested(x)\n"
        "\n"
        "async def main():\n"
        "    return helper(1)\n",
        encoding="utf-8",
    )
    (ws / "bad.py").write_text("def broken(:\n", encoding="utf-8")
    (ws / ".git").mkdir(exist_ok=True)
    (ws / ".git" / "ignored.py").write_text("def secret(): pass\n", encoding="utf-8")
    (ws / "note.txt").write_text("def not_python(): pass\n", encoding="utf-8")
    return ws


def test_symbol_index_extracts_definitions_and_skips_invalid(tmp_path: Path) -> None:
    index = SymbolIndex.build(_workspace(tmp_path))
    names = [symbol.qualified_name for symbol in index.symbols]
    assert names == [
        "Worker",
        "Worker.run",
        "Worker.fetch",
        "helper",
        "helper.nested",
        "main",
    ]
    worker_run = next(symbol for symbol in index.symbols if symbol.qualified_name == "Worker.run")
    assert isinstance(worker_run, Symbol)
    assert worker_run.kind == "method"
    assert worker_run.path == "pkg/mod.py"
    assert worker_run.line == 2
    assert worker_run.end_line == 3
    assert "value: int" in worker_run.signature
    assert "async" in next(s for s in index.symbols if s.name == "fetch").signature
    assert all(not s.path.startswith(".git") for s in index.symbols)


def test_symbol_search_ranking_filters_and_limits(tmp_path: Path) -> None:
    index = SymbolIndex.build(_workspace(tmp_path))
    exact = index.search("helper")
    assert exact[0].qualified_name == "helper"
    assert any(item.qualified_name == "helper.nested" for item in exact)
    methods = index.search("run", kinds=("method",))
    assert [item.qualified_name for item in methods] == ["Worker.run"]
    classes = index.search("worker", kinds=("class",))
    assert [item.qualified_name for item in classes] == ["Worker"]
    limited = index.search("e", max_results=2)
    assert len(limited) == 2
    assert index.search("run", path_prefix="other/") == ()
    with pytest.raises(SymbolIndexError):
        index.search("")
    with pytest.raises(SymbolIndexError):
        index.search("x", max_results=0)
    with pytest.raises(SymbolIndexError):
        index.search("x", kinds=("bogus",))


def test_symbol_index_save_load_and_validation(tmp_path: Path) -> None:
    index = SymbolIndex.build(_workspace(tmp_path))
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    index.save(a)
    SymbolIndex.build(_workspace(tmp_path)).save(b)
    assert a.read_bytes() == b.read_bytes()
    loaded = SymbolIndex.load(a)
    assert loaded == index
    payload = json.loads(a.read_text(encoding="utf-8"))
    payload["schema_version"] = 99
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(SymbolIndexError):
        SymbolIndex.load(bad)
    bad.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "symbols": [
                    {
                        "name": "x",
                        "qualified_name": "x",
                        "kind": "function",
                        "path": "../escape.py",
                        "line": 1,
                        "end_line": 1,
                        "signature": "def x()",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(SymbolIndexError):
        SymbolIndex.load(bad)


def test_find_symbol_tool_in_extended_registry(tmp_path: Path) -> None:
    from agi_coding_agent.coding_tools import workspace_registry
    from agi_coding_agent.policy import Policy
    from agi_coding_agent.registry import ToolCall
    from agi_coding_agent.tools import WorkspaceTools

    ws = _workspace(tmp_path)
    registry = workspace_registry(WorkspaceTools(ws), extended=True)
    result = registry.invoke(
        ToolCall("s1", "find_symbol", {"query": "run", "kinds": ["method"]}), Policy()
    )
    assert result.ok is True
    assert "pkg/mod.py:2-3" in result.output
    assert "Worker.run" in result.output
    assert registry.invoke(ToolCall("s2", "find_symbol", {}), Policy()).ok is False
    assert registry.invoke(ToolCall("s3", "find_symbol", {"query": "x", "kinds": "bad"}), Policy()).ok is False


def test_cli_symbols_query(tmp_path, capsys) -> None:
    from agi_coding_agent.cli import main

    ws = _workspace(tmp_path)
    assert main(["symbols", str(ws), "--query", "helper", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [item["qualified_name"] for item in payload][:1] == ["helper"]
    assert main(["symbols", str(ws), "--query", "run"]) == 0
    assert "Worker.run" in capsys.readouterr().out
    assert main(["symbols", str(tmp_path / "missing"), "--query", "x"]) == 2
    assert "error:" in capsys.readouterr().err
