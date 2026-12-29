import shutil
from pathlib import Path

import pytest

from agi_coding_agent.sandbox import DockerSandbox, SandboxConfig

pytestmark = pytest.mark.skipif(shutil.which("docker") is None, reason="docker unavailable")


def test_docker_sandbox_runs_python_in_workspace(tmp_path: Path) -> None:
    (tmp_path / "hello.txt").write_text("hi", encoding="utf-8")
    sandbox = DockerSandbox(tmp_path, SandboxConfig(image="python:3.11-slim", timeout_seconds=120))
    result = sandbox.run(["python", "-c", "print(open('hello.txt').read())"])
    assert result.returncode == 0
    assert not result.timed_out
    assert "hi" in result.output


def test_docker_sandbox_blocks_network(tmp_path: Path) -> None:
    sandbox = DockerSandbox(tmp_path, SandboxConfig(image="python:3.11-slim", timeout_seconds=120))
    result = sandbox.run(
        [
            "python",
            "-c",
            "import socket; socket.create_connection(('1.1.1.1', 80), 2)",
        ]
    )
    assert result.returncode != 0
    assert not result.timed_out
