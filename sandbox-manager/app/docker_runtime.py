"""Docker runtime adapter for user-scoped AIO sandboxes."""

from __future__ import annotations

import shlex
from pathlib import Path
import subprocess
import threading


class DockerRuntime:
    """Small Docker CLI adapter; it is the only sandbox component with daemon access."""

    def __init__(self, *, container_prefix: str = "artoo-sandbox") -> None:
        self.container_prefix = container_prefix

    def _container_name(self, owner_key: str) -> str:
        return f"{self.container_prefix}-{owner_key.replace('/', '-')}"

    def _inspect(self, container_id: str) -> str | None:
        result = subprocess.run(["docker", "inspect", "-f", "{{.Id}}", container_id], capture_output=True, text=True)
        return result.stdout.strip() if result.returncode == 0 else None

    def create(self, owner_key: str, workspace_root: str, image: str) -> str:
        name = self._container_name(owner_key)
        existing_id = self._inspect(name)
        if existing_id:
            return existing_id
        cmd = [
            "docker", "run", "-d", "--name", name,
            "-v", f"{workspace_root}:/mnt/user-data:rw",
            "-e", "BROWSER_NO_SANDBOX=--no-sandbox",
            "--label", f"artoo.sandbox.owner={owner_key}",
            "--label", "artoo.sandbox.managed=true",
            image,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"failed to create sandbox: {result.stderr.strip()}")
        container_id = result.stdout.strip()
        # The derived artoo-aio image preinstalls python-docx. Keep a guarded
        # fallback for a base official AIO image so existing deployments remain
        # usable; the normal prewarmed path does no network package install.
        probe = subprocess.run(
            ["docker", "exec", container_id, "python3", "-c", "import docx"],
            capture_output=True, text=True, timeout=30,
        )
        if probe.returncode != 0:
            bootstrap = subprocess.run(
                ["docker", "exec", container_id, "python3", "-m", "pip", "install",
                 "--disable-pip-version-check", "--no-input", "--quiet", "python-docx==1.2.0"],
                capture_output=True, text=True, timeout=180,
            )
            if bootstrap.returncode != 0:
                subprocess.run(["docker", "rm", "-f", container_id], capture_output=True, text=True)
                raise RuntimeError(f"failed to bootstrap AIO office dependencies: {bootstrap.stderr.strip()}")
        return container_id

    def exec(self, container_id: str, command: str, workdir: str, env: dict[str, str], timeout: float, on_output):
        if not self._inspect(container_id):
            raise RuntimeError(f"sandbox container is gone: {container_id}")
        if not Path(workdir).is_absolute():
            workdir = f"/mnt/user-data/{workdir}"
        env_args: list[str] = []
        for key, value in env.items():
            env_args.extend(["-e", f"{key}={value}"])
        cmd = ["docker", "exec", "-w", workdir, *env_args, container_id, "sh", "-lc", command]

        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
        error: list[BaseException] = []

        def read(stream_name, pipe):
            try:
                for chunk in iter(pipe.readline, ""):
                    if chunk:
                        on_output(stream_name, chunk)
            except BaseException as exc:  # noqa: BLE001
                error.append(exc)

        readers = [
            threading.Thread(target=read, args=("stdout", proc.stdout), daemon=True),
            threading.Thread(target=read, args=("stderr", proc.stderr), daemon=True),
        ]
        for reader in readers:
            reader.start()
        try:
            return proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            return 124
        finally:
            for reader in readers:
                reader.join(timeout=2)

    def remove(self, container_id: str) -> None:
        subprocess.run(["docker", "rm", "-f", container_id], capture_output=True, text=True)
