from pathlib import Path

import pytest

from agi_coding_agent.checkpoint import WorkspaceCheckpoint
from agi_coding_agent.coding_tools import workspace_registry
from agi_coding_agent.patch import PatchError, PatchResult, apply_unified_patch
from agi_coding_agent.policy import Policy
from agi_coding_agent.registry import ToolCall

MODIFY_PATCH = """--- a/calc.py
+++ b/calc.py
@@ -1,2 +1,2 @@
 def add(a, b):
-    return a - b
+    return a + b
"""

NEW_FILE_PATCH = """--- /dev/null
+++ b/new.txt
@@ -0,0 +1,2 @@
+hello
+world
"""

DELETE_PATCH = """--- a/old.txt
+++ /dev/null
@@ -1,1 +0,0 @@
-bye
"""


def test_apply_modify_add_delete_and_dry_run(tmp_path: Path) -> None:
    (tmp_path / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (tmp_path / "old.txt").write_text("bye\n", encoding="utf-8")
    patch = MODIFY_PATCH + NEW_FILE_PATCH + DELETE_PATCH
    dry = apply_unified_patch(tmp_path, patch, Policy(allow_write=True), dry_run=True)
    assert isinstance(dry, PatchResult)
    assert dry.dry_run is True
    assert dry.applied is False
    assert (tmp_path / "calc.py").read_text(encoding="utf-8") == "def add(a, b):\n    return a - b\n"
    assert not (tmp_path / "new.txt").exists()
    assert (tmp_path / "old.txt").exists()

    result = apply_unified_patch(tmp_path, patch, Policy(allow_write=True))
    assert result.applied is True
    assert [stat.path for stat in result.files] == ["calc.py", "new.txt", "old.txt"]
    assert [stat.action for stat in result.files] == ["modify", "add", "delete"]
    assert (tmp_path / "calc.py").read_text(encoding="utf-8") == "def add(a, b):\n    return a + b\n"
    assert (tmp_path / "new.txt").read_text(encoding="utf-8") == "hello\nworld\n"
    assert not (tmp_path / "old.txt").exists()


def test_apply_patch_is_all_or_nothing_on_context_mismatch(tmp_path: Path) -> None:
    (tmp_path / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    with pytest.raises(PatchError):
        apply_unified_patch(tmp_path, MODIFY_PATCH + NEW_FILE_PATCH, Policy(allow_write=True))
    assert not (tmp_path / "new.txt").exists()
    assert (tmp_path / "calc.py").read_text(encoding="utf-8") == "def add(a, b):\n    return a + b\n"


def test_apply_patch_requires_write_policy_and_rejects_traversal(tmp_path: Path) -> None:
    (tmp_path / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    with pytest.raises(PermissionError):
        apply_unified_patch(tmp_path, MODIFY_PATCH, Policy())
    escape = """--- a/../escape.py
+++ b/../escape.py
@@ -1,1 +1,1 @@
-x
+y
"""
    with pytest.raises(PatchError):
        apply_unified_patch(tmp_path, escape, Policy(allow_write=True))


def test_apply_patch_validates_syntax(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("one\n", encoding="utf-8")
    with pytest.raises(PatchError):
        apply_unified_patch(tmp_path, "", Policy(allow_write=True))
    with pytest.raises(PatchError):
        apply_unified_patch(tmp_path, "not a patch\n", Policy(allow_write=True))
    bad_hunk = """--- a/a.txt
+++ b/a.txt
@@ -1,2 +1,2 @@
 one
-short
+new
"""
    with pytest.raises(PatchError):
        apply_unified_patch(tmp_path, bad_hunk, Policy(allow_write=True))


def test_patch_roundtrip_with_checkpoint(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "a.py").write_text("alpha = 1\nbeta = 2\n", encoding="utf-8")
    store = tmp_path / "cp"
    cp = WorkspaceCheckpoint(workspace, store)
    manifest = cp.create()
    (workspace / "a.py").write_text("alpha = 10\nbeta = 2\n", encoding="utf-8")
    (workspace / "b.py").write_text("new = True\n", encoding="utf-8")
    patch_text = cp.patch(manifest.checkpoint_id)
    cp.restore(manifest.checkpoint_id)
    assert not (workspace / "b.py").exists()
    apply_unified_patch(workspace, patch_text, Policy(allow_write=True))
    assert (workspace / "a.py").read_text(encoding="utf-8") == "alpha = 10\nbeta = 2\n"
    assert (workspace / "b.py").read_text(encoding="utf-8") == "new = True\n"


def test_apply_patch_rolls_back_on_mid_apply_write_failure(tmp_path: Path, monkeypatch) -> None:
    import os

    (tmp_path / "a.txt").write_text("one\n", encoding="utf-8")
    (tmp_path / "b.txt").write_text("two\n", encoding="utf-8")
    patch = """--- a/a.txt
+++ b/a.txt
@@ -1,1 +1,1 @@
-one
+ONE
--- a/b.txt
+++ b/b.txt
@@ -1,1 +1,1 @@
-two
+TWO
"""
    real_replace = os.replace
    calls = 0

    def flaky_replace(src, dst):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("disk full")
        return real_replace(src, dst)

    monkeypatch.setattr("agi_coding_agent.patch.os.replace", flaky_replace)
    with pytest.raises(PatchError):
        apply_unified_patch(tmp_path, patch, Policy(allow_write=True))
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "one\n"
    assert (tmp_path / "b.txt").read_text(encoding="utf-8") == "two\n"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["a.txt", "b.txt"]


def test_apply_patch_tool_in_extended_registry(tmp_path: Path) -> None:
    from agi_coding_agent.tools import WorkspaceTools

    (tmp_path / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    policy = Policy(allow_write=True)
    registry = workspace_registry(WorkspaceTools(tmp_path, policy), extended=True)
    denied = registry.invoke(ToolCall("p0", "apply_patch", {"patch": MODIFY_PATCH}), Policy())
    assert denied.ok is False
    result = registry.invoke(ToolCall("p1", "apply_patch", {"patch": MODIFY_PATCH}), policy)
    assert result.ok is True
    assert "modified calc.py" in result.output
    assert (tmp_path / "calc.py").read_text(encoding="utf-8") == "def add(a, b):\n    return a + b\n"
