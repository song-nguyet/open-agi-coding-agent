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
