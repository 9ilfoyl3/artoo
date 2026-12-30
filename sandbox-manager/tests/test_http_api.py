from pathlib import Path
import base64
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.http_api import SandboxApp
from app.manager import SandboxConfig, SandboxManager
from app.manager import ExecutionResult
from fastapi.testclient import TestClient
from app.manager import OwnerState


class FakeRuntime:
    def __init__(self):
        self.created = []

    def create(self, owner_key, workspace_root, image):
        self.created.append((owner_key, workspace_root, image))
        return "container-1"

    def exec(self, container_id, command, workdir, env, timeout, on_output):
        on_output("stdout", "hello")
        return 0

    def remove(self, container_id):
        return None


def test_exec_http_contract_exposes_workspace_and_stream_events(tmp_path):
    mgr = SandboxManager(runtime=FakeRuntime(), root=tmp_path, image="aio:test", config=SandboxConfig())
    client = TestClient(SandboxApp(mgr).app)
    response = client.post("/v1/exec", json={
        "tenant_id": "t1", "owner_id": "u1", "session_id": "s1", "command": "pwd"
    })
    assert response.status_code == 200
    lines = [__import__("json").loads(line) for line in response.text.splitlines() if line]
    assert lines[0] == {"type": "output", "stream": "stdout", "chunk": "hello"}
    assert lines[-1]["type"] == "result"
    assert lines[-1]["exit_code"] == 0
    assert lines[-1]["workdir"].endswith("/sessions/s1/work")


def test_exec_http_rejects_bad_owner_and_path(tmp_path):
    mgr = SandboxManager(runtime=FakeRuntime(), root=tmp_path, image="aio:test")
    client = TestClient(SandboxApp(mgr).app)
    response = client.post("/v1/exec", json={
        "tenant_id": "t1", "owner_id": "u1", "session_id": "s1", "command": "pwd", "workdir": "../s2/work"
    })
    assert response.status_code == 400


def test_warm_http_creates_owner_container_before_first_exec(tmp_path):
    runtime = FakeRuntime()
    mgr = SandboxManager(runtime=runtime, root=tmp_path, image="aio:test")
    client = TestClient(SandboxApp(mgr).app)
    response = client.post("/v1/warm", json={"tenant_id": "t1", "owner_id": "u1"})
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "owner_key": "t1/u1"}
    assert len(runtime.created) == 1
    second = client.post("/v1/warm", json={"tenant_id": "t1", "owner_id": "u1"})
    assert second.status_code == 200
    assert len(runtime.created) == 1


def test_write_work_file_http_contract_and_path_validation(tmp_path):
    mgr = SandboxManager(runtime=FakeRuntime(), root=tmp_path, image="aio:test")
    client = TestClient(SandboxApp(mgr).app)
    response = client.post("/v1/write-work-file", json={
        "tenant_id": "t1",
        "owner_id": "u1",
        "session_id": "s1",
        "path": ".artoo/logs/bash/output.log",
        "content": "full output\n",
    })

    assert response.status_code == 200
    assert response.json() == {"path": ".artoo/logs/bash/output.log"}
    work_root = tmp_path / "t1" / "u1" / "sessions" / "s1" / "work"
    assert (work_root / ".artoo/logs/bash/output.log").read_text() == "full output\n"

    escaped = client.post("/v1/write-work-file", json={
        "tenant_id": "t1",
        "owner_id": "u1",
        "session_id": "s1",
        "path": "../s2/output.log",
        "content": "nope",
    })
    assert escaped.status_code == 400


def test_read_work_file_http_contract(tmp_path):
    mgr = SandboxManager(runtime=FakeRuntime(), root=tmp_path, image="aio:test")
    work_root = tmp_path / "t1" / "u1" / "sessions" / "s1" / "work"
    image_path = work_root / ".artoo/previews/page.png"
    image_path.parent.mkdir(parents=True)
    image_path.write_bytes(b"\x89PNG\r\n\x1a\npayload")
    client = TestClient(SandboxApp(mgr).app)

    response = client.post("/v1/read-work-file", json={
        "tenant_id": "t1",
        "owner_id": "u1",
        "session_id": "s1",
        "path": ".artoo/previews/page.png",
    })

    assert response.status_code == 200
    assert response.content == b"\x89PNG\r\n\x1a\npayload"


def test_write_binary_work_file_http_contract(tmp_path):
    mgr = SandboxManager(runtime=FakeRuntime(), root=tmp_path, image="aio:test")
    client = TestClient(SandboxApp(mgr).app)
    payload = b"\x00\xffskill"

    response = client.post("/v1/write-work-file", json={
        "tenant_id": "t1",
        "owner_id": "u1",
        "session_id": "s1",
        "path": ".artoo/skills/demo/asset.bin",
        "content_base64": base64.b64encode(payload).decode("ascii"),
        "mode": 0o755,
    })

    assert response.status_code == 200
    target = (
        tmp_path / "t1" / "u1" / "sessions" / "s1" / "work" /
        ".artoo/skills/demo/asset.bin"
    )
    assert target.read_bytes() == payload

    invalid = client.post("/v1/write-work-file", json={
        "tenant_id": "t1",
        "owner_id": "u1",
        "session_id": "s1",
        "path": ".artoo/skills/demo/other.bin",
        "content": "text",
        "content_base64": "dGV4dA==",
    })
    assert invalid.status_code == 400
