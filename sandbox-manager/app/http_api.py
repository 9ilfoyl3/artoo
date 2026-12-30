"""Minimal sandbox-manager HTTP API used by Artoo backend tools."""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from .docker_runtime import DockerRuntime
from .manager import SandboxConfig, SandboxManager


class ReadRequest(BaseModel):
    tenant_id: str
    owner_id: str
    session_id: str
    path: str


class WriteWorkFileRequest(BaseModel):
    tenant_id: str
    owner_id: str
    session_id: str
    path: str
    content: str | None = None
    content_base64: str | None = None
    mode: int | None = Field(default=None, ge=0, le=0o777)


class WarmRequest(BaseModel):
    tenant_id: str
    owner_id: str
    session_id: str | None = None


class ExecRequest(BaseModel):
    tenant_id: str
    owner_id: str
    session_id: str
    command: str
    workdir: str = "."
    timeout: float = Field(default=300.0, gt=0, le=3600)


class SandboxApp:
    def __init__(self, manager: SandboxManager) -> None:
        self.manager = manager

        @asynccontextmanager
        async def lifespan(_app: FastAPI):
            reaper = asyncio.create_task(self._reaper())
            try:
                yield
            finally:
                reaper.cancel()
                await asyncio.gather(reaper, return_exceptions=True)

        self.app = FastAPI(title="Artoo Sandbox Manager", lifespan=lifespan)
        self.app.add_api_route("/health", self.health, methods=["GET"])
        self.app.add_api_route("/v1/warm", self.warm, methods=["POST"])
        self.app.add_api_route("/v1/exec", self.exec, methods=["POST"])
        self.app.add_api_route("/v1/reap", self.reap, methods=["POST"])
        self.app.add_api_route("/v1/read-output", self.read_output, methods=["POST"])
        self.app.add_api_route("/v1/write-work-file", self.write_work_file, methods=["POST"])
        self.app.add_api_route("/v1/read-work-file", self.read_work_file, methods=["POST"])

    def _validate_identity(self, tenant_id: str, owner_id: str) -> None:
        from .manager import _checked_id
        _checked_id(tenant_id, "tenant_id")
        _checked_id(owner_id, "owner_id")

    def health(self):
        return {"status": "ok", "containers": len(self.manager.owners)}

    async def _reaper(self) -> None:
        while True:
            await asyncio.sleep(self.manager.config.reap_interval_seconds)
            try:
                await asyncio.to_thread(self.manager.reap_idle)
            except Exception:
                # A transient runtime error must not kill the lifecycle worker.
                continue

    async def warm(self, request: WarmRequest):
        try:
            self._validate_identity(request.tenant_id, request.owner_id)
            state = await asyncio.to_thread(
                self.manager.warm,
                request.tenant_id,
                request.owner_id,
                request.session_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {"status": "ready", "owner_key": state.owner_key}

    async def exec(self, request: ExecRequest):
        try:
            self.manager._assert_workdir(request.tenant_id, request.owner_id, request.session_id, request.workdir)
            self._validate_identity(request.tenant_id, request.owner_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        import queue
        output_queue: queue.Queue = queue.Queue()
        loop = asyncio.get_running_loop()

        def emit(stream, chunk):
            loop.call_soon_threadsafe(output_queue.put, (stream, chunk))

        def run():
            try:
                result = self.manager.exec(
                    request.tenant_id, request.owner_id, request.session_id,
                    request.command, session_workdir=request.workdir, timeout=request.timeout,
                    on_output=emit,
                )
                loop.call_soon_threadsafe(output_queue.put, ("result", result))
            except BaseException as exc:
                loop.call_soon_threadsafe(output_queue.put, ("error", exc))

        task = asyncio.create_task(asyncio.to_thread(run))
        async def body():
            while True:
                try:
                    kind, value = await asyncio.to_thread(output_queue.get, True, 0.5)
                except Exception:
                    if task.done() and output_queue.empty():
                        break
                    continue
                if kind == "result":
                    payload = {
                        "exit_code": value.exit_code,
                        "workdir": value.workdir,
                    }
                    yield json.dumps({"type": "result", **payload}) + "\n"
                    break
                if kind == "error":
                    yield json.dumps({"type": "error", "message": str(value)}) + "\n"
                    break
                yield json.dumps({"type": "output", "stream": kind, "chunk": value}) + "\n"
        return StreamingResponse(body(), media_type="application/x-ndjson")

    async def read_output(self, request: ReadRequest):
        try:
            return Response(content=self.manager.read_output(request.tenant_id, request.owner_id, request.session_id, request.path), media_type="application/octet-stream")
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="artifact not found") from exc

    async def write_work_file(self, request: WriteWorkFileRequest):
        try:
            self._validate_identity(request.tenant_id, request.owner_id)
            if (request.content is None) == (request.content_base64 is None):
                raise ValueError("provide exactly one of content or content_base64")
            content: str | bytes
            if request.content_base64 is not None:
                try:
                    content = base64.b64decode(
                        request.content_base64,
                        validate=True,
                    )
                except (binascii.Error, ValueError) as exc:
                    raise ValueError("content_base64 is not valid base64") from exc
            else:
                content = request.content or ""
            path = await asyncio.to_thread(
                self.manager.write_work_file,
                request.tenant_id,
                request.owner_id,
                request.session_id,
                request.path,
                content,
                request.mode,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"path": path}

    async def read_work_file(self, request: ReadRequest):
        try:
            self._validate_identity(request.tenant_id, request.owner_id)
            content = await asyncio.to_thread(
                self.manager.read_work_file,
                request.tenant_id,
                request.owner_id,
                request.session_id,
                request.path,
            )
            return Response(content=content, media_type="application/octet-stream")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="work file not found") from exc

    async def reap(self):
        return {"removed": self.manager.reap_idle()}


def create_app() -> FastAPI:
    import os

    root = Path(os.environ.get("SANDBOX_DATA_ROOT", "/var/lib/artoo/sandboxes"))
    image = os.environ.get("SANDBOX_IMAGE", "artoo-aio:latest")
    manager = SandboxManager(
        runtime=DockerRuntime(),
        root=root,
        image=image,
        config=SandboxConfig(
            idle_ttl_seconds=int(os.environ.get("SANDBOX_IDLE_TTL_SECONDS", "1800")),
            max_active_containers=int(os.environ.get("SANDBOX_MAX_ACTIVE_CONTAINERS", "20")),
            max_executions_per_container=int(os.environ.get("SANDBOX_MAX_CONCURRENCY", "2")),
            reap_interval_seconds=int(os.environ.get("SANDBOX_REAP_INTERVAL_SECONDS", "60")),
        ),
    )
    return SandboxApp(manager).app


def _read_session_output(manager: SandboxManager, request: ReadRequest) -> bytes:
    from urllib.parse import unquote

    manager._ensure_workspace(request.tenant_id, request.owner_id, request.session_id)
    relative = unquote(request.path).replace("\\", "/").lstrip("/")
    prefix = f"mnt/user-data/sessions/{request.session_id}/outputs/"
    if relative.startswith(prefix):
        relative = relative[len(prefix):]
    if relative.startswith("sessions/") or ".." in relative.split("/"):
        raise ValueError("artifact path must be under current session outputs")
    output_root = manager._owner_path(request.tenant_id, request.owner_id) / "sessions" / request.session_id / "outputs"
    candidate = (output_root / relative).resolve()
    try:
        candidate.relative_to(output_root.resolve())
    except ValueError as exc:
        raise ValueError("artifact path must be under current session outputs") from exc
    if not candidate.is_file():
        raise FileNotFoundError(request.path)
    return candidate.read_bytes()
