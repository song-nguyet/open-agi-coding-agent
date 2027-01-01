import json
from pathlib import Path

import pytest

from agi_coding_agent.checkpoint import CheckpointError, WorkspaceCheckpoint


def test_checkpoint_create_diff_restore(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "a.txt").write_text("one\n", encoding="utf-8")
    (workspace / "sub").mkdir()
    (workspace / "sub" / "b.txt").write_text("two\n", encoding="utf-8")
    cp = WorkspaceCheckpoint(workspace, tmp_path / "cp")
    manifest = cp.create()
    assert manifest.file_count == 2
    assert manifest.total_bytes == 8
    assert cp.diff(manifest.checkpoint_id) == ()

    (workspace / "a.txt").write_text("changed\n", encoding="utf-8")
    (workspace / "sub" / "b.txt").unlink()
    (workspace / "new.txt").write_text("new\n", encoding="utf-8")
    diff = cp.diff(manifest.checkpoint_id)
    assert diff == (
        ("modified", "a.txt"),
        ("removed", "sub/b.txt"),
        ("added", "new.txt"),
    )

    cp.restore(manifest.checkpoint_id)
    assert (workspace / "a.txt").read_text(encoding="utf-8") == "one\n"
    assert (workspace / "sub" / "b.txt").read_text(encoding="utf-8") == "two\n"
    assert not (workspace / "new.txt").exists()
    assert cp.diff(manifest.checkpoint_id) == ()


def test_checkpoint_ignores_git_and_rejects_bad_paths(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / ".git").mkdir()
    (workspace / ".git" / "HEAD").write_text("ref\n", encoding="utf-8")
    (workspace / "a.txt").write_text("one\n", encoding="utf-8")
    cp = WorkspaceCheckpoint(workspace, tmp_path / "cp")
    manifest = cp.create()
    assert manifest.file_count == 1
    with pytest.raises(CheckpointError):
        WorkspaceCheckpoint(workspace, workspace / "inside")
    with pytest.raises(CheckpointError):
        cp.restore("../escape")


def test_checkpoint_rejects_symlinks_and_limits(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "a.txt").write_text("one\n", encoding="utf-8")
    (workspace / "link").symlink_to(workspace / "a.txt")
    cp = WorkspaceCheckpoint(workspace, tmp_path / "cp")
    with pytest.raises(CheckpointError):
        cp.create()
    (workspace / "link").unlink()
    cp = WorkspaceCheckpoint(workspace, tmp_path / "cp", max_files=1)
    assert cp.create().file_count == 1
    (workspace / "b.txt").write_text("two\n", encoding="utf-8")
    with pytest.raises(CheckpointError):
        cp.create()


def test_checkpoint_create_is_repeatable_and_manifest_validated(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "a.txt").write_text("one\n", encoding="utf-8")
    cp = WorkspaceCheckpoint(workspace, tmp_path / "cp")
    first = cp.create()
    second = cp.create()
    assert first.checkpoint_id == second.checkpoint_id
    assert first.manifest_path.exists()
    with pytest.raises(CheckpointError):
        cp.diff("does-not-exist")


def test_checkpoint_patch_is_bounded_and_includes_added_removed(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "a.txt").write_text("one\ntwo\n", encoding="utf-8")
    (workspace / "gone.txt").write_text("bye\n", encoding="utf-8")
    cp = WorkspaceCheckpoint(workspace, tmp_path / "cp")
    manifest = cp.create()
    (workspace / "a.txt").write_text("one\nchanged\n", encoding="utf-8")
    (workspace / "gone.txt").unlink()
    (workspace / "new.txt").write_text("hello\n", encoding="utf-8")
    patch = cp.patch(manifest.checkpoint_id)
    assert "--- a/a.txt" in patch
    assert "+++ b/a.txt" in patch
    assert "-two" in patch
    assert "+changed" in patch
    assert "--- a/gone.txt" in patch
    assert "+++ b/new.txt" in patch
    assert "+hello" in patch
    small = cp.patch(manifest.checkpoint_id, max_chars=20)
    assert len(small) <= 40
    with pytest.raises(CheckpointError):
        cp.patch(manifest.checkpoint_id, max_chars=0)


@pytest.mark.parametrize("damage", ["corrupted", "missing"])
def test_checkpoint_restore_validates_before_mutating_workspace(
    tmp_path: Path, damage: str
) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    original = workspace / "a.txt"
    original.write_text("original\n", encoding="utf-8")
    last = workspace / "z.txt"
    last.write_text("original\n", encoding="utf-8")
    cp = WorkspaceCheckpoint(workspace, tmp_path / "cp")
    manifest = cp.create()
    original.write_text("changed\n", encoding="utf-8")
    added = workspace / "added.txt"
    added.write_text("keep me\n", encoding="utf-8")
    cache = workspace / ".pytest_cache"
    cache.mkdir()
    cached = cache / "state"
    cached.write_text("also keep me\n", encoding="utf-8")
    saved = manifest.manifest_path.parent / "files" / last.name
    if damage == "missing":
        saved.unlink()
    else:
        saved.write_text("corrupt!\n", encoding="utf-8")

    with pytest.raises(CheckpointError, match=damage):
        cp.restore(manifest.checkpoint_id)
    assert original.read_text(encoding="utf-8") == "changed\n"
    assert added.read_text(encoding="utf-8") == "keep me\n"
    assert cached.read_text(encoding="utf-8") == "also keep me\n"


def test_checkpoint_patch_redacts_secret_values(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "config.py").write_text('api_key = "old-secret-value"\n', encoding="utf-8")
    cp = WorkspaceCheckpoint(workspace, tmp_path / "cp")
    manifest = cp.create()
    (workspace / "config.py").write_text('api_key = "new-secret-value"\n', encoding="utf-8")
    patch = cp.patch(manifest.checkpoint_id)
    assert "old-secret-value" not in patch
    assert "new-secret-value" not in patch
    assert "[REDACTED]" in patch
    preview = cp.patch(manifest.checkpoint_id, max_chars=10)
    assert len(preview) <= 10


def test_checkpoint_delete_removes_snapshot_and_rejects_missing(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "a.txt").write_text("one\n", encoding="utf-8")
    cp = WorkspaceCheckpoint(workspace, tmp_path / "cp")
    manifest = cp.create()
    assert len(cp.list()) == 1
    cp.delete(manifest.checkpoint_id)
    assert cp.list() == ()
    assert not manifest.manifest_path.parent.exists()
    with pytest.raises(CheckpointError):
        cp.delete(manifest.checkpoint_id)
    with pytest.raises(CheckpointError):
        cp.delete("../escape")


def test_checkpoint_verify_detects_corruption_and_cli(tmp_path, capsys) -> None:
    from agi_coding_agent.cli import main

    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "a.txt").write_text("one\n", encoding="utf-8")
    store = tmp_path / "cp"
    cp = WorkspaceCheckpoint(workspace, store)
    manifest = cp.create()
    assert cp.verify(manifest.checkpoint_id) == ()
    stored = store / manifest.checkpoint_id / "files" / "a.txt"
    stored.write_text("corrupt\n", encoding="utf-8")
    issues = cp.verify(manifest.checkpoint_id)
    assert issues == ("checksum mismatch: a.txt",)
    assert (
        main(
            [
                "checkpoint",
                "verify",
                "--workspace",
                str(workspace),
                "--store",
                str(store),
                "--checkpoint-id",
                manifest.checkpoint_id,
                "--json",
            ]
        )
        == 1
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["issues"] == ["checksum mismatch: a.txt"]
    stored.write_text("one\n", encoding="utf-8")
    assert (
        main(
            [
                "checkpoint",
                "verify",
                "--workspace",
                str(workspace),
                "--store",
                str(store),
                "--checkpoint-id",
                manifest.checkpoint_id,
            ]
        )
        == 0
    )
    assert "ok" in capsys.readouterr().out
    assert (
        main(
            [
                "checkpoint",
                "verify",
                "--workspace",
                str(workspace),
                "--store",
                str(store),
                "--checkpoint-id",
                "missing",
            ]
        )
        == 2
    )
    assert "error:" in capsys.readouterr().err
