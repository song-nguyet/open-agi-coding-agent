"""Workspace-scoped tools; privileged operations are disabled by default."""

from __future__ import annotations

import math
import os
import selectors
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from .policy import Policy
from .repository import RepositoryReader, SearchHit


class ShellResult:
    def __init__(self, returncode: int | None, output: str, timed_out: bool = False) -> None:
        self.returncode = returncode
        self.output = output
        self.timed_out = timed_out


class WorkspaceTools:
    def __init__(self, workspace: Path, policy: Policy | None = None) -> None:
        self.workspace = workspace.expanduser().resolve()
        if not self.workspace.exists() or not self.workspace.is_dir():
            raise ValueError("workspace must be an existing directory")
        self.policy = policy or Policy()

    def read_file(self, relative_path: str) -> str:
        path = self.policy.workspace_path(self.workspace, relative_path)
        if not path.is_file() or path.stat().st_size > self.policy.max_file_bytes:
            raise ValueError("file is missing, not regular, or exceeds size limit")
        return path.read_text(encoding="utf-8")

    def write_file(self, relative_path: str, content: str) -> None:
        self.policy.require_write()
        if len(content.encode("utf-8")) > self.policy.max_file_bytes:
            raise ValueError("content exceeds size limit")
        path = self.policy.workspace_path(self.workspace, relative_path)
        if path.is_symlink():
            raise PermissionError("symlink writes are not allowed")
        if path.exists() and not path.is_file():
            raise ValueError("target path is not a regular file")
        temporary: Path | None = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=path.parent, delete=False
            ) as handle:
                temporary = Path(handle.name)
                handle.write(content)
            os.replace(temporary, path)
            temporary = None
        except OSError as exc:
            raise ValueError("could not write workspace file") from exc
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def search_files(
        self, needle: str, max_hits: int = 50, path_prefix: str | None = None
    ) -> tuple[SearchHit, ...]:
        if not needle or max_hits < 1:
            raise ValueError("needle and max_hits must be positive")
        return RepositoryReader(self.workspace, self.policy).search(
            needle, max_hits=max_hits, path_prefix=path_prefix
        )

    def delete_file(self, relative_path: str) -> None:
        self.policy.require_write()
        path = self.policy.workspace_path(self.workspace, relative_path)
        if path.is_symlink() or not path.is_file():
            raise ValueError("path is not a regular file")
        path.unlink()

    def replace_in_file(self, relative_path: str, old_text: str, new_text: str) -> None:
        self.policy.require_write()
        if not old_text:
            raise ValueError("old_text must not be empty")
        content = self.read_file(relative_path)
        occurrences = content.count(old_text)
        if occurrences == 0:
            raise ValueError("old_text was not found")
        if occurrences > 1:
            raise ValueError("old_text matches multiple locations")
        self.write_file(relative_path, content.replace(old_text, new_text, 1))

    def run_shell(self, argv: list[str], timeout_seconds: float = 30.0) -> ShellResult:
        self.policy.require_shell()
        if not argv or any(not part or "\x00" in part for part in argv):
            raise ValueError("argv must contain non-empty strings")
        allowed: set[str] = set()
        for command in self.policy.allowed_commands:
            resolved = shutil.which(command)
            if resolved is not None:
                allowed.add(str(Path(resolved).resolve()))
        resolved_executable = shutil.which(argv[0])
        if resolved_executable is None or str(Path(resolved_executable).resolve()) not in allowed:
            raise PermissionError("command is not in the approved allowlist")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive and finite")
        clean_env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(self.workspace),
            "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        process = subprocess.Popen(
            [resolved_executable, *argv[1:]],
            cwd=self.workspace,
            env=clean_env,
            shell=False,
            start_new_session=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        assert process.stdout is not None
        output = bytearray()
        selector = selectors.DefaultSelector()
        selector.register(process.stdout, selectors.EVENT_READ)
        deadline = time.monotonic() + timeout_seconds
        timed_out = False
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = process.poll() is None
                break
            ready = selector.select(min(remaining, 0.1))
            if ready:
                chunk = os.read(process.stdout.fileno(), 4096)
                if chunk:
                    room = max(0, self.policy.max_output_bytes - len(output))
                    output.extend(chunk[:room])
                elif process.poll() is not None:
                    break
            elif process.poll() is not None:
                break
            if len(output) >= self.policy.max_output_bytes:
                break
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        selector.close()
        decoded = bytes(output).decode("utf-8", errors="replace")
        return ShellResult(None if timed_out else process.returncode, decoded, timed_out=timed_out)
