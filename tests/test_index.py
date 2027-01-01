import json
from pathlib import Path

import pytest

from agi_coding_agent.context import ContextAssembler
from agi_coding_agent.index import RepositoryIndex, RepositoryIndexError, SearchSnippet


def _workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "src").mkdir()
    (ws / "src" / "a.py").write_text("alpha\nbeta unique_needle gamma\n", encoding="utf-8")
    (ws / "b.md").write_text("unique_needle docs\n", encoding="utf-8")
    (ws / ".git").mkdir()
    (ws / ".git" / "config").write_text("unique_needle\n", encoding="utf-8")
    (ws / "binary.bin").write_bytes(b"\x00unique_needle\x01")
    return ws


def test_index_builds_and_searches_ranked_snippets(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    index = RepositoryIndex.build(ws)
    results = index.search("unique_needle")
    assert results
    assert all(isinstance(item, SearchSnippet) for item in results)
    assert {item.path for item in results} == {"src/a.py", "b.md"}
    assert results[0].score >= results[1].score
    assert any("unique_needle" in item.excerpt for item in results)
    a_hit = next(item for item in results if item.path == "src/a.py")
    assert a_hit.start_line == 1
    assert a_hit.end_line == 2
    assert index.search("not_in_repo") == ()


def test_index_redacts_secrets_and_skips_binary_git(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    (ws / "secret.py").write_text('api_key = "sk-123456789"\nneedle\n', encoding="utf-8")
    index = RepositoryIndex.build(ws)
    results = index.search("needle")
    dumped = json.dumps([snippet.excerpt for snippet in results])
    assert "sk-123456789" not in dumped
    assert all(".git" not in snippet.path and "binary" not in snippet.path for snippet in results)


def test_index_validation_and_limits(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    with pytest.raises(RepositoryIndexError):
        RepositoryIndex.build(ws, max_files=1)
    top = RepositoryIndex.build(ws)
    with pytest.raises(RepositoryIndexError):
        top.search("")
    with pytest.raises(RepositoryIndexError):
        top.search("needle", max_results=0)
    with pytest.raises(RepositoryIndexError):
        RepositoryIndex.build(tmp_path / "missing")


def test_index_and_context_respect_denied_paths(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "secret.txt").write_text("hidden data\n", encoding="utf-8")
    (ws / "ok.py").write_text("def helper():\n    return 1\n", encoding="utf-8")
    packet = ContextAssembler(denied_paths=("secret*",)).build("hidden helper", ws)
    assert "ok.py" in packet.text
    assert "secret.txt" not in packet.text
    index = RepositoryIndex.build(ws, denied_paths=("secret*",))
    assert all(not chunk.path.startswith("secret") for chunk in index.chunks)
    assert any(chunk.path == "ok.py" for chunk in index.chunks)


def test_index_save_load_roundtrip_deterministic(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    index = RepositoryIndex.build(ws)
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    index.save(a)
    RepositoryIndex.build(ws).save(b)
    assert a.read_bytes() == b.read_bytes()
    loaded = RepositoryIndex.load(a)
    assert loaded.search("unique_needle") == index.search("unique_needle")
    payload = json.loads(a.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"schema_version": 99, "chunks": []}), encoding="utf-8")
    with pytest.raises(RepositoryIndexError):
        RepositoryIndex.load(bad)
    bad.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "chunks": [
                    {
                        "path": "../escape.py",
                        "start_line": 1,
                        "end_line": 1,
                        "excerpt": "x",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(RepositoryIndexError):
        RepositoryIndex.load(bad)


def test_context_assembler_includes_index_snippets(tmp_path: Path) -> None:
    ws = _workspace(tmp_path)
    index = RepositoryIndex.build(ws)
    packet = ContextAssembler(repository_index=index, max_snippets=1).build(
        "alpha unique_needle logic", ws
    )
    assert "Relevant code:" in packet.text
    assert packet.index_refs == ("src/a.py:1-2",)
    assert "unique_needle" in packet.text
    empty = ContextAssembler(repository_index=index).build("zzzz_no_match", ws)
    assert empty.index_refs == ()


def test_index_load_rejects_symlink_and_oversized_file(tmp_path: Path, monkeypatch) -> None:
    from agi_coding_agent import index as index_module

    ws = _workspace(tmp_path)
    path = tmp_path / "index.json"
    RepositoryIndex.build(ws).save(path)
    link = tmp_path / "link.json"
    link.symlink_to(path)
    with pytest.raises(RepositoryIndexError):
        RepositoryIndex.load(link)
    monkeypatch.setattr(index_module, "MAX_INDEX_BYTES", 10)
    with pytest.raises(RepositoryIndexError):
        RepositoryIndex.load(path)
