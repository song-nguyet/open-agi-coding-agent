"""Container sandbox adapter for isolated command execution."""

from __future__ import annotations

import os
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path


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
        if self.timeout_seconds <= 0 or self.max_output_bytes < 1 or self.pids_limit < 1:
            raise ValueError("sandbox limits must be positive")


@dataclass(frozen=True)
class SandboxResult:
    returncode: int | None
    output: str
    timed_out: bool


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

    def run(self, argv: list[str]) -> SandboxResult:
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
            output, _ = process.communicate(timeout=self.config.timeout_seconds)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(process.pid, signal.SIGKILL)
            output, _ = process.communicate()
        decoded = output[: self.config.max_output_bytes].decode("utf-8", errors="replace")
        if timed_out:
            return SandboxResult(None, decoded, True)
        return SandboxResult(process.returncode, decoded, False)
