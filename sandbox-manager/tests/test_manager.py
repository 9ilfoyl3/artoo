from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.manager import SandboxManager, SandboxConfig


class FakeRuntime:
    def __init__(self):
        self.created = []
        self.removed = []
        self.executions = []

    def create(self, owner_key, workspace_root, image):
        container_id = f"c{len(self.created) + 1}"
        self.created.append((container_id, owner_key, workspace_root, image))
        return container_id

    def exec(self, container_id, command, workdir, env, timeout, on_output):
        self.executions.append((container_id, command, workdir, env, timeout))
        on_output("stdout", "ok\n")
        return 0

    def remove(self, container_id):
        self.removed.append(container_id)


def manager(tmp_path, **kwargs):
    runtime = FakeRuntime()
    mgr = SandboxManager(
        runtime=runtime,
        root=tmp_path,
        image="aio:test",
        config=SandboxConfig(**kwargs),
        clock=lambda: 1000,
    )
    return mgr, runtime


def test_owner_gets_one_container_and_sessions_get_isolated_dirs(tmp_path):
    mgr, runtime = manager(tmp_path)
    a = mgr.exec("t1", "u1", "s1", "pwd", session_workdir=".")
    b = mgr.exec("t1", "u1", "s2", "pwd", session_workdir=".")
    assert len(runtime.created) == 1  # owner container is reused across sessions
    assert a.owner_key == b.owner_key
    assert (tmp_path / "t1" / "u1" / "sessions" / "s1" / "work").is_dir()
    assert (tmp_path / "t1" / "u1" / "sessions" / "s2" / "work").is_dir()
    assert runtime.executions[0][2] == "/mnt/user-data/sessions/s1/work"
    assert runtime.executions[1][2] == "/mnt/user-data/sessions/s2/work"


def test_owner_reuses_container_across_sessions(tmp_path):
    mgr, runtime = manager(tmp_path)
    mgr.exec("t1", "u1", "s1", "true")
    mgr.ensure_owner("t1", "u1")
    mgr.exec("t1", "u1", "s2", "true")
    assert len(runtime.created) == 1
    assert runtime.executions[0][0] == runtime.executions[1][0]


def test_idle_reaper_removes_container_but_keeps_workspace(tmp_path):
    mgr, runtime = manager(tmp_path, idle_ttl_seconds=10)
    mgr.exec("t1", "u1", "s1", "true")
    workspace = tmp_path / "t1" / "u1" / "sessions" / "s1" / "work" / "a.txt"
    workspace.write_text("keep")
    assert mgr.reap_idle(now=1011) == ["c1"]
    assert runtime.removed == ["c1"]
    assert workspace.read_text() == "keep"


def test_reaper_does_not_remove_busy_owner(tmp_path):
    mgr, runtime = manager(tmp_path, idle_ttl_seconds=10)
    mgr.exec("t1", "u1", "s1", "true")
    mgr.mark_busy("t1", "u1", 1)
    assert mgr.reap_idle(now=2000) == []
    mgr.mark_idle("t1", "u1")
    assert mgr.reap_idle(now=2001) == ["c1"]


def test_path_escape_rejected(tmp_path):
    mgr, _ = manager(tmp_path)
    try:
        mgr.exec("t1", "u1", "s1", "true", session_workdir="../s2/work")
    except ValueError as exc:
        assert "workdir" in str(exc)
    else:
        raise AssertionError("expected path escape rejection")


def test_owner_container_id_is_rediscovered_after_manager_restart(tmp_path):
    mgr, runtime = manager(tmp_path)
    state = mgr.ensure_owner("t1", "u1")
    other_runtime = FakeRuntime()
    other = SandboxManager(runtime=other_runtime, root=tmp_path, image="aio:test")
    assert other.ensure_owner("t1", "u1").container_id == state.container_id
    assert other_runtime.created == []


def test_missing_container_is_recreated_on_exec(tmp_path):
    class GoneRuntime(FakeRuntime):
        def __init__(self):
            super().__init__(); self.count = 0
        def exec(self, *args, **kwargs):
            self.count += 1
            if self.count == 1:
                raise RuntimeError("sandbox container is gone")
            return 0
    rt = GoneRuntime()
    mgr = SandboxManager(runtime=rt, root=tmp_path, image="aio:test")
    first = mgr.exec("t1", "u1", "s1", "true")
    assert first.exit_code == 0
    assert len(rt.created) == 2
