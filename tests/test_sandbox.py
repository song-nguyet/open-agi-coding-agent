from pathlib import Path

import pytest

from agi_coding_agent.policy import Policy
from agi_coding_agent.sandbox import DockerSandbox, SandboxConfig, SandboxedWorkspaceTools


def test_docker_sandbox_command_is_locked_down(workspace: Path) -> None:
    sandbox = DockerSandbox(workspace, SandboxConfig(image="python:3.11-slim"))
    command = sandbox.build_command(["pytest", "-q"])
    assert command[:3] == ["docker", "run", "--rm"]
    assert "--network" in command
    assert command[command.index("--network") + 1] == "none"
    assert "--read-only" in command
    assert f"{workspace.resolve()}:/workspace:rw" in command
    assert command[-3:] == ["python:3.11-slim", "pytest", "-q"]


def test_docker_sandbox_drops_privileges(workspace: Path) -> None:
    command = DockerSandbox(workspace).build_command(["pytest", "-q"])
    assert command[command.index("--cap-drop") + 1] == "ALL"
    assert command[command.index("--security-opt") + 1] == "no-new-privileges"


def test_docker_sandbox_rejects_invalid_argv(workspace: Path) -> None:
    sandbox = DockerSandbox(workspace)
    with pytest.raises(ValueError):
        sandbox.build_command([])
    with pytest.raises(ValueError):
        sandbox.build_command(["pytest", ""])
    with pytest.raises(ValueError):
        sandbox.build_command(["pytest", "bad\x00arg"])


def test_docker_sandbox_requires_existing_workspace(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        DockerSandbox(tmp_path / "missing")
    with pytest.raises(ValueError):
        SandboxConfig(timeout_seconds=0)


def test_docker_sandbox_factory_selects_image(workspace: Path) -> None:
    from agi_coding_agent.sandbox import docker_sandbox_factory

    factory = docker_sandbox_factory("agent-sandbox:test")
    sandbox = factory(workspace)
    assert isinstance(sandbox, DockerSandbox)
    assert sandbox.config.image == "agent-sandbox:test"
    with pytest.raises(ValueError):
        docker_sandbox_factory("  ")


def test_sandbox_config_validates_memory_and_cpus() -> None:
    assert SandboxConfig(memory="1g", cpus="2").memory == "1g"
    with pytest.raises(ValueError):
        SandboxConfig(memory="lots")
    with pytest.raises(ValueError):
        SandboxConfig(memory="0")
    with pytest.raises(ValueError):
        SandboxConfig(cpus="0")
    with pytest.raises(ValueError):
        SandboxConfig(cpus="nan")


def test_sandbox_config_rejects_non_finite_timeout() -> None:
    with pytest.raises(ValueError):
        SandboxConfig(timeout_seconds=float("nan"))


@pytest.mark.parametrize(("requested", "expected"), [(2.0, 2.0), (120.0, 60.0)])
def test_docker_shell_honors_timeout_without_exceeding_sandbox_limit(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, requested: float, expected: float
) -> None:
    observed: list[float] = []

    class Process:
        stdout = object()
        returncode = 0

        def communicate(self, *, timeout: float) -> tuple[bytes, None]:
            observed.append(timeout)
            return b"ok", None

    monkeypatch.setattr("agi_coding_agent.sandbox.subprocess.Popen", lambda *a, **kw: Process())
    policy = Policy(allow_shell=True, allowed_commands=("python",))
    sandbox = DockerSandbox(workspace)
    tools = SandboxedWorkspaceTools(workspace, policy, sandbox)
    assert tools.run_shell(["python", "--version"], timeout_seconds=requested).output == "ok"
    sandbox.run(["python", "--version"])
    assert observed == [expected, 60.0]
