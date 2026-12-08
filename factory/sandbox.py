"""Docker sandbox manager.

Runs a locked-down container with the repository mounted read-write at a fixed
path. Network is disabled, resources are capped and the process runs as a
non-root user. Only shell commands reach into the container; the host keeps all
secrets.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass
from pathlib import Path

try:  # imported lazily so unit tests for tools don't require docker installed
    import docker
    from docker.errors import DockerException
except Exception:  # pragma: no cover - exercised only when docker is absent
    docker = None
    DockerException = Exception


DEFAULT_IMAGE = "ssf-sandbox:latest"
CONTAINER_WORKSPACE = "/workspace"


class SandboxError(RuntimeError):
    pass


@dataclass
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str
    truncated: bool = False


class Sandbox:
    def __init__(
        self,
        host_workspace: str | Path,
        image: str = DEFAULT_IMAGE,
        mem_limit: str = "512m",
        nano_cpus: int = 1_000_000_000,  # 1 CPU
        pids_limit: int = 256,
        container_workspace: str = CONTAINER_WORKSPACE,
    ):
        if docker is None:
            raise SandboxError(
                "The 'docker' package is not importable. Run `uv pip install docker`."
            )
        self.host_workspace = Path(host_workspace).resolve()
        self.image = image
        self.mem_limit = mem_limit
        self.nano_cpus = nano_cpus
        self.pids_limit = pids_limit
        self.container_workspace = container_workspace
        self._client = None
        self._container = None

    # -- lifecycle ----------------------------------------------------------
    def start(self) -> "Sandbox":
        try:
            self._client = docker.from_env()
            self._client.ping()
        except DockerException as exc:
            raise SandboxError(
                "Cannot reach the Docker daemon. Is Docker Desktop running?"
            ) from exc

        if not self.host_workspace.is_dir():
            raise SandboxError(f"Workspace does not exist: {self.host_workspace}")

        self._container = self._client.containers.run(
            self.image,
            command=["sleep", "infinity"],
            detach=True,
            working_dir=self.container_workspace,
            volumes={str(self.host_workspace): {"bind": self.container_workspace, "mode": "rw"}},
            network_disabled=True,
            mem_limit=self.mem_limit,
            nano_cpus=self.nano_cpus,
            pids_limit=self.pids_limit,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges"],
            # Never mount secrets; the host env is not forwarded.
            environment={},
        )
        return self

    def exec(self, command: str, timeout: int = 120, max_output: int = 20_000) -> ExecResult:
        if self._container is None:
            raise SandboxError("Sandbox is not running. Call start() first.")

        # `timeout` (coreutils) enforces a wall-clock cap inside the container.
        wrapped = ["timeout", "--signal=KILL", str(int(timeout)), "bash", "-lc", command]
        try:
            exit_code, output = self._container.exec_run(
                wrapped,
                workdir=self.container_workspace,
                demux=True,
            )
        except DockerException as exc:
            return ExecResult(exit_code=1, stdout="", stderr=f"sandbox error: {exc}")

        stdout_b, stderr_b = output if isinstance(output, tuple) else (output, b"")
        stdout = (stdout_b or b"").decode("utf-8", errors="replace")
        stderr = (stderr_b or b"").decode("utf-8", errors="replace")

        truncated = False
        if len(stdout) > max_output:
            stdout = stdout[:max_output]
            truncated = True
        if len(stderr) > max_output:
            stderr = stderr[:max_output]
            truncated = True

        return ExecResult(exit_code=exit_code, stdout=stdout, stderr=stderr, truncated=truncated)

    def stop(self) -> None:
        if self._container is not None:
            try:
                self._container.remove(force=True)
            except DockerException:
                pass
            finally:
                self._container = None

    def __enter__(self) -> "Sandbox":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()


def build_image(image: str = DEFAULT_IMAGE, context: str | Path = "sandbox") -> None:
    """Build the sandbox image from the `sandbox/` Dockerfile."""
    if docker is None:
        raise SandboxError("The 'docker' package is not importable.")
    client = docker.from_env()
    client.images.build(path=str(Path(context).resolve()), tag=image, rm=True)
