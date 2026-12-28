from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import subprocess
from app.docker_runtime import DockerRuntime


def test_docker_runtime_exec_streams_and_returns_exit_code():
    # This test requires a real Docker daemon and a tiny local image. It is
    # intentionally skipped when Docker is unavailable; CI should run it with
    # SANDBOX_TEST_IMAGE=alpine:3.20.
    import os
    import pytest
    image = os.environ.get("SANDBOX_TEST_IMAGE", "enterprise-public-cn-beijing.cr.volces.com/vefaas-public/all-in-one-sandbox:latest")
    try:
        subprocess.run(["docker", "image", "inspect", image], capture_output=True, check=True)
    except Exception:
        pytest.skip("sandbox test image unavailable")
    runtime = DockerRuntime()
    cid = runtime.create("tenant-test/owner-test", "/tmp/artoo-sandbox-workspace", image)
    try:
        chunks = []
        code = runtime.exec(cid, "printf hello", "/mnt/user-data", {}, 10, lambda s, c: chunks.append((s, c)))
        assert code == 0
        assert "".join(c for _, c in chunks) == "hello"
    finally:
        runtime.remove(cid)
