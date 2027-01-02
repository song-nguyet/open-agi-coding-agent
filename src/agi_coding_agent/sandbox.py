"""Container sandbox adapter for isolated command execution."""

from __future__ import annotations

import math
import os
import re
import signal
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .policy import Policy, PolicyViolation
from .repository import SearchHit
from .tools import WorkspaceTools


class SandboxError(RuntimeError):
    """Raised when the sandbox cannot be prepared or started."""


@dataclass(frozen=True)
class SandboxConfig:
    image: str = "python:3.11-slim"
    network: bool = False
    timeout_seconds: float = 60.0
    max_output_bytes: int = 64_000
    memory: str = "512m"
    cpus: str = "1"
    pids_limit: int = 128

    def __post_init__(self) -> None:
        if not self.image.strip():
            raise ValueError("image must be non-empty")
        if (
            not math.isfinite(self.timeout_seconds)
            or self.timeout_seconds <= 0
            or self.max_output_bytes < 1
            or self.pids_limit < 1
        ):
            raise ValueError("sandbox limits must be positive and finite")
        if not re.fullmatch(r"[1-9][0-9]*[bkmg]?", self.memory, flags=re.IGNORECASE):
            raise ValueError("memory must look like a positive docker size such as 512m or 1g")
        try:
            cpu_count = float(self.cpus)
        except (TypeError, ValueError) as exc:
            raise ValueError("cpus must be a positive number") from exc
        if not math.isfinite(cpu_count) or cpu_count <= 0:
            raise ValueError("cpus must be a positive finite number")


@dataclass(frozen=True)
class SandboxResult:
    returncode: int | None
    output: str
    timed_out: bool


class CommandRunner(Protocol):
    def run(self, argv: list[str]) -> SandboxResult:
        ...


class SandboxedWorkspaceTools:
    """Workspace files on the host, shell commands routed through a sandbox."""

    def __init__(
        self,
        workspace: Path,
        policy: Policy | None = None,
        sandbox: CommandRunner | None = None,
    ) -> None:
        self.policy = policy or Policy()
        self._files = WorkspaceTools(workspace, self.policy)
        self.workspace = self._files.workspace
        self.sandbox: CommandRunner = sandbox or DockerSandbox(workspace)

    def read_file(self, relative_path: str) -> str:
        return self._files.read_file(relative_path)

    def write_file(self, relative_path: str, content: str) -> None:
        self._files.write_file(relative_path, content)

    def search_files(
        self, needle: str, max_hits: int = 50, path_prefix: str | None = None
    ) -> tuple[SearchHit, ...]:
        return self._files.search_files(needle, max_hits=max_hits, path_prefix=path_prefix)

    def replace_in_file(self, relative_path: str, old_text: str, new_text: str) -> None:
        self._files.replace_in_file(relative_path, old_text, new_text)

    def delete_file(self, relative_path: str) -> None:
        self._files.delete_file(relative_path)

    def run_shell(self, argv: list[str], timeout_seconds: float = 30.0) -> SandboxResult:
        self.policy.require_shell()
        if not argv or any(not part or "\x00" in part or "\n" in part for part in argv):
            raise ValueError("argv must contain non-empty strings")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive and finite")
        if "/" in argv[0] or argv[0] not in self.policy.allowed_commands:
            raise PolicyViolation("command is not in the approved allowlist")
        if isinstance(self.sandbox, DockerSandbox):
            return self.sandbox.run(argv, timeout_seconds=timeout_seconds)
        return self.sandbox.run(argv)


class DockerSandbox:
    """Run commands in a locked-down container with the workspace mounted."""

    def __init__(self, workspace: Path, config: SandboxConfig | None = None) -> None:
        resolved = workspace.expanduser().resolve(strict=True)
        if not resolved.is_dir():
            raise ValueError("workspace must be an existing directory")
        self.workspace = resolved
        self.config = config or SandboxConfig()

    def build_command(self, argv: list[str]) -> list[str]:
        if not argv or any(not part or "\x00" in part for part in argv):
            raise ValueError("argv must contain non-empty strings")
        network = "bridge" if self.config.network else "none"
        uid = getattr(os, "getuid", lambda: 1000)()
        gid = getattr(os, "getgid", lambda: 1000)()
        return [
            "docker",
            "run",
            "--rm",
            "--network",
            network,
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m",
            "--memory",
            self.config.memory,
            "--cpus",
            self.config.cpus,
            "--pids-limit",
            str(self.config.pids_limit),
            "--user",
            f"{uid}:{gid}",
            "-v",
            f"{self.workspace}:/workspace:rw",
            "-w",
            "/workspace",
            self.config.image,
            *argv,
        ]

    def run(
        self, argv: list[str], *, timeout_seconds: float | None = None
    ) -> SandboxResult:
        timeout = self.config.timeout_seconds
        if timeout_seconds is not None:
            if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
                raise ValueError("timeout_seconds must be positive and finite")
            timeout = min(timeout, timeout_seconds)
        command = self.build_command(argv)
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        assert process.stdout is not None
        timed_out = False
        try:
            output, _ = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(process.pid, signal.SIGKILL)
            output, _ = process.communicate()
        decoded = output[: self.config.max_output_bytes].decode("utf-8", errors="replace")
        if timed_out:
            return SandboxResult(None, decoded, True)
        return SandboxResult(process.returncode, decoded, False)


def docker_sandbox_factory(image: str) -> Callable[[Path], DockerSandbox]:
    """Build a sandbox factory that uses one container image for every workspace."""
    if not image.strip():
        raise ValueError("sandbox image must be non-empty")
    config = SandboxConfig(image=image.strip())

    def factory(workspace: Path) -> DockerSandbox:
        return DockerSandbox(workspace, config)

    return factory
