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


def test_symbols_cli_respects_denied_paths(tmp_path, capsys) -> None:
    from agi_coding_agent.cli import main

    ws = _workspace(tmp_path)
    (ws / "secret.py").write_text("def hidden():\n    pass\n", encoding="utf-8")
    assert (
        main(
            [
                "symbols",
                str(ws),
                "--query",
                "hidden",
                "--deny-path",
                "secret*",
                "--json",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload == []
    assert (
        main(
            [
                "symbols",
                str(ws),
                "--references",
                "helper",
                "--deny-path",
                "pkg/*",
                "--json",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload == []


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


def test_reference_search_finds_uses_and_skips_definitions(tmp_path: Path) -> None:
    from agi_coding_agent.symbols import Reference, find_references

    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "use.py").write_text(
        "def helper(value):\n"
        "    return value\n"
        "\n"
        "x = helper(1)\n"
        "obj.helper(2)\n"
        "def helper2():\n"
        "    return helper\n",
        encoding="utf-8",
    )
    refs = find_references(ws, "helper")
    assert refs
    assert all(isinstance(item, Reference) for item in refs)
    lines = [(item.path, item.line, item.kind) for item in refs]
    assert ("use.py", 4, "name") in lines
    assert ("use.py", 5, "attribute") in lines
    assert ("use.py", 7, "name") in lines
    assert all(item.line != 1 for item in refs)
    assert all(len(item.context) <= 200 for item in refs)
    assert find_references(ws, "helper", max_results=1).__len__() == 1
    with pytest.raises(SymbolIndexError):
        find_references(ws, "")
    with pytest.raises(SymbolIndexError):
        find_references(ws, "helper", max_results=0)


def test_find_references_tool_and_cli(tmp_path, capsys) -> None:
    from agi_coding_agent.cli import main
    from agi_coding_agent.coding_tools import workspace_registry
    from agi_coding_agent.policy import Policy
    from agi_coding_agent.registry import ToolCall
    from agi_coding_agent.tools import WorkspaceTools

    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "m.py").write_text("def target():\n    pass\n\ntarget()\n", encoding="utf-8")
    registry = workspace_registry(WorkspaceTools(ws), extended=True)
    result = registry.invoke(
        ToolCall("r1", "find_references", {"name": "target"}), Policy()
    )
    assert result.ok is True
    assert "m.py:4 name" in result.output
    assert registry.invoke(ToolCall("r2", "find_references", {}), Policy()).ok is False

    assert main(["symbols", str(ws), "--references", "target", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload[0]["path"] == "m.py"
    assert payload[0]["line"] == 4


def test_cli_symbols_can_save_index(tmp_path, capsys) -> None:
    from agi_coding_agent.cli import main

    ws = _workspace(tmp_path)
    out = tmp_path / "symbols.json"
    assert main(["symbols", str(ws), "--output", str(out)]) == 0
    capsys.readouterr()
    assert SymbolIndex.load(out) == SymbolIndex.build(ws)


def test_symbol_index_redacts_secret_defaults(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    fake = "sk-" + "Q" * 24
    (ws / "leak.py").write_text(f'def leak(api_key="{fake}") -> None:\n    pass\n', encoding="utf-8")
    index = SymbolIndex.build(ws)
    symbol = index.symbols[0]
    assert fake not in symbol.signature
    assert "[REDACTED]" in symbol.signature
    assert fake not in json.dumps(index.to_dict())


def test_symbol_index_load_rejects_symlink_and_oversized_file(
    tmp_path: Path, monkeypatch
) -> None:
    from agi_coding_agent import symbols as symbols_module

    ws = _workspace(tmp_path)
    path = tmp_path / "symbols.json"
    SymbolIndex.build(ws).save(path)
    link = tmp_path / "link.json"
    link.symlink_to(path)
    with pytest.raises(SymbolIndexError):
        SymbolIndex.load(link)
    monkeypatch.setattr(symbols_module, "MAX_SYMBOL_INDEX_BYTES", 10)
    with pytest.raises(SymbolIndexError):
        SymbolIndex.load(path)
