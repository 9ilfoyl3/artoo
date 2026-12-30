"""User-scoped sandbox lifecycle and session workspace routing."""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol


class Runtime(Protocol):
    def create(self, owner_key: str, workspace_root: str, image: str) -> str: ...
    def exec(self, container_id: str, command: str, workdir: str, env: dict[str, str], timeout: float, on_output: Callable[[str, str], None]) -> int: ...
    def remove(self, container_id: str) -> None: ...


@dataclass(frozen=True)
class SandboxConfig:
    idle_ttl_seconds: int = 1800
    max_active_containers: int = 20
    max_executions_per_container: int = 2
    reap_interval_seconds: int = 60


@dataclass
class OwnerState:
    owner_key: str
    container_id: str
    active_executions: int = 0
    last_used_at: float = 0.0


@dataclass(frozen=True)
class ExecutionResult:
    exit_code: int
    workdir: str
    owner_key: str
    session_id: str
    events: list[tuple[str, str]] = field(default_factory=list)


_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def _checked_id(value: str, name: str) -> str:
    if not value or not _SAFE_ID.fullmatch(value):
        raise ValueError(f"invalid {name}")
    return value


def _checked_relative_workdir(value: str, session_dir: Path) -> str:
    raw = value or "."
    candidate = session_dir / raw
    resolved = candidate.resolve()
    try:
        resolved.relative_to(session_dir.resolve())
    except ValueError as exc:
        raise ValueError("workdir escapes session workspace") from exc
    return str(resolved)


class SandboxManager:
    def __init__(self, *, runtime: Runtime, root: Path, image: str, config: SandboxConfig | None = None, clock: Callable[[], float] | None = None) -> None:
        self.runtime = runtime
        self.root = root
        self.image = image
        self.config = config or SandboxConfig()
        self.clock = clock or time.monotonic
        self.owners: dict[str, OwnerState] = {}
        self._lock = threading.RLock()

    @staticmethod
    def owner_key(tenant_id: str, owner_id: str) -> str:
        return f"{_checked_id(tenant_id, 'tenant_id')}/{_checked_id(owner_id, 'owner_id')}"

    def _owner_path(self, tenant_id: str, owner_id: str) -> Path:
        return self.root / _checked_id(tenant_id, "tenant_id") / _checked_id(owner_id, "owner_id")

    def _ensure_workspace(self, tenant_id: str, owner_id: str, session_id: str) -> Path:
        _checked_id(session_id, "session_id")
        session_dir = self._owner_path(tenant_id, owner_id) / "sessions" / session_id
        for name in ("work", "uploads", "outputs"):
            (session_dir / name).mkdir(parents=True, exist_ok=True)
        return session_dir

    def _persisted_container(self, owner_key: str) -> str | None:
        path = self.root / ".owners" / (owner_key.replace("/", "__") + ".id")
        if not path.is_file():
            return None
        container_id = path.read_text().strip()
        return container_id or None

    def _persist_owner(self, owner_key: str, container_id: str) -> None:
        path = self.root / ".owners" / (owner_key.replace("/", "__") + ".id")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(container_id)

    def _forget_owner(self, owner_key: str) -> None:
        path = self.root / ".owners" / (owner_key.replace("/", "__") + ".id")
        path.unlink(missing_ok=True)

    def ensure_owner(self, tenant_id: str, owner_id: str) -> OwnerState:
        with self._lock:
            key = self.owner_key(tenant_id, owner_id)
            state = self.owners.get(key)
            if state is not None:
                state.last_used_at = self.clock()
                return state
            workspace_root = str(self._owner_path(tenant_id, owner_id))
            container_id = self._persisted_container(key)
            if container_id is None:
                container_id = self.runtime.create(key, workspace_root, self.image)
                self._persist_owner(key, container_id)
            state = OwnerState(owner_key=key, container_id=container_id, last_used_at=self.clock())
            self.owners[key] = state
            return state

    def warm(self, tenant_id: str, owner_id: str, session_id: str | None = None) -> OwnerState:
        """Create or reuse the owner's AIO container before the first bash call."""
        if session_id:
            self._ensure_workspace(tenant_id, owner_id, session_id)
        return self.ensure_owner(tenant_id, owner_id)

    def _assert_workdir(self, tenant_id: str, owner_id: str, session_id: str, session_workdir: str | None) -> str:
        self._ensure_workspace(tenant_id, owner_id, session_id)
        host_session = self._owner_path(tenant_id, owner_id) / "sessions" / session_id / "work"
        _checked_relative_workdir(session_workdir or ".", host_session)
        rel = (session_workdir or ".").strip("/") or "."
        return f"/mnt/user-data/sessions/{session_id}/work" if rel == "." else f"/mnt/user-data/sessions/{session_id}/work/{rel}"

    def exec(self, tenant_id: str, owner_id: str, session_id: str, command: str, *, session_workdir: str = ".", timeout: float = 300.0, on_output=None) -> ExecutionResult:
        key = self.owner_key(tenant_id, owner_id)
        self._assert_workdir(tenant_id, owner_id, session_id, session_workdir)
        with self._lock:
            state = self.ensure_owner(tenant_id, owner_id)
            state.active_executions += 1
        workdir = self._assert_workdir(tenant_id, owner_id, session_id, session_workdir)
        env = {
            "HOME": f"/tmp/artoo/{session_id}/home",
            "TMPDIR": f"/tmp/artoo/{session_id}/tmp",
        }
        try:
            output: list[tuple[str, str]] = []
            def collect(stream, chunk):
                output.append((stream, chunk))
                if on_output is not None:
                    on_output(stream, chunk)
            exit_code = self.runtime.exec(state.container_id, command, workdir, env, timeout, collect)
            state.last_used_at = self.clock()
            return ExecutionResult(exit_code=exit_code, workdir=workdir, owner_key=key, session_id=session_id, events=output)
        except Exception as exc:
            # A recycled container can disappear between inspect and exec. Recreate
            # once from the persisted owner/workspace and retry the same command.
            if "container is gone" in str(exc).lower() or "No such container" in str(exc):
                with self._lock:
                    self.runtime.remove(state.container_id)
                    self._forget_owner(key)
                    state.container_id = self.runtime.create(key, str(self._owner_path(tenant_id, owner_id)), self.image)
                    self._persist_owner(key, state.container_id)
                output = []
                def collect(stream, chunk):
                    output.append((stream, chunk))
                    if on_output is not None:
                        on_output(stream, chunk)
                exit_code = self.runtime.exec(state.container_id, command, workdir, env, timeout, collect)
                state.last_used_at = self.clock()
                return ExecutionResult(exit_code=exit_code, workdir=workdir, owner_key=key, session_id=session_id, events=output)
            raise
        finally:
            with self._lock:
                state.active_executions = max(0, state.active_executions - 1)

    def mark_busy(self, tenant_id: str, owner_id: str, count: int = 1) -> None:
        with self._lock:
            state = self.owners.get(self.owner_key(tenant_id, owner_id))
            if state is not None:
                state.active_executions += count

    def mark_idle(self, tenant_id: str, owner_id: str) -> None:
        with self._lock:
            state = self.owners.get(self.owner_key(tenant_id, owner_id))
            if state is not None:
                state.active_executions = max(0, state.active_executions - 1)
                state.last_used_at = self.clock()

    def reap_idle(self, *, now: float | None = None) -> list[str]:
        with self._lock:
            now = self.clock() if now is None else now
            victims = [
                state for state in self.owners.values()
                if state.active_executions == 0 and now - state.last_used_at >= self.config.idle_ttl_seconds
            ]
            victims.sort(key=lambda state: state.last_used_at)
            overflow = max(0, len(self.owners) - self.config.max_active_containers)
            if overflow:
                free = [s for s in self.owners.values() if s.active_executions == 0]
                free.sort(key=lambda s: s.last_used_at)
                for state in free[:overflow]:
                    if state not in victims:
                        victims.append(state)
            removed: list[str] = []
            for state in victims:
                if state.active_executions:
                    continue
                self.runtime.remove(state.container_id)
                self._forget_owner(state.owner_key)
                removed.append(state.container_id)
                self.owners.pop(state.owner_key, None)
            return removed

    def read_output(self, tenant_id: str, owner_id: str, session_id: str, path: str) -> bytes:
        self._ensure_workspace(tenant_id, owner_id, session_id)
        relative = path.replace("\\", "/").lstrip("/")
        prefix = f"/mnt/user-data/sessions/{session_id}/outputs/"
        if relative.startswith("mnt/user-data/"):
            relative = relative[len("mnt/user-data/"):]
        if relative.startswith(f"sessions/{session_id}/outputs/"):
            relative = relative[len(f"sessions/{session_id}/outputs/"):]
        if relative.startswith("outputs/"):
            relative = relative[len("outputs/"):]
        if not relative or ".." in relative.split("/"):
            raise ValueError("artifact path must be under current session outputs")
        root = self._owner_path(tenant_id, owner_id) / "sessions" / session_id / "outputs"
        candidate = (root / relative).resolve()
        try:
            candidate.relative_to(root.resolve())
        except ValueError as exc:
            raise ValueError("artifact path must be under current session outputs") from exc
        if not candidate.is_file():
            raise FileNotFoundError(path)
        return candidate.read_bytes()

    def write_work_file(
        self,
        tenant_id: str,
        owner_id: str,
        session_id: str,
        path: str,
        content: str | bytes,
        mode: int | None = None,
    ) -> str:
        session_dir = self._ensure_workspace(tenant_id, owner_id, session_id)
        work_root = (session_dir / "work").resolve()
        raw_path = (path or "").strip()
        if not raw_path:
            raise ValueError("work file path is required")
        candidate = Path(raw_path)
        if candidate.is_absolute():
            raise ValueError("work file path must be relative to the session work directory")
        target = Path(_checked_relative_workdir(raw_path, work_root))
        if target == work_root:
            raise ValueError("work file path must name a file")
        if mode is not None and (mode < 0 or mode > 0o777):
            raise ValueError("work file mode must be between 000 and 777")
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
        if mode is not None:
            target.chmod(mode)
        return target.relative_to(work_root).as_posix()

    def read_work_file(
        self,
        tenant_id: str,
        owner_id: str,
        session_id: str,
        path: str,
    ) -> bytes:
        session_dir = self._ensure_workspace(tenant_id, owner_id, session_id)
        work_root = (session_dir / "work").resolve()
        raw_path = (path or "").strip()
        if not raw_path:
            raise ValueError("work file path is required")
        candidate = Path(raw_path)
        if candidate.is_absolute():
            raise ValueError("work file path must be relative to the session work directory")
        target = Path(_checked_relative_workdir(raw_path, work_root))
        if not target.is_file():
            raise FileNotFoundError(path)
        return target.read_bytes()
