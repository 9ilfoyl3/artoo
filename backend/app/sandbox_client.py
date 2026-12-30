"""HTTP client for the user-scoped sandbox manager."""

from __future__ import annotations

import base64

import httpx

from app.config import get_settings


class SandboxClient:
    def __init__(self, base_url: str | None = None, timeout: float = 3600.0) -> None:
        self.base_url = (base_url or get_settings().sandbox_manager_url).rstrip("/")
        self.timeout = timeout

    async def warm(self, *, tenant_id: str, owner_id: str, session_id: str | None = None) -> dict:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/v1/warm",
                json={
                    "tenant_id": tenant_id,
                    "owner_id": owner_id,
                    "session_id": session_id,
                },
            )
            response.raise_for_status()
            return response.json()

    async def exec(self, *, tenant_id: str, owner_id: str, session_id: str, command: str, workdir: str = ".", timeout: float = 300.0, on_output=None) -> dict:
        import json
        stdout, stderr, events = [], [], []
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            async with client.stream(
                "POST", f"{self.base_url}/v1/exec",
                json={"tenant_id": tenant_id, "owner_id": owner_id, "session_id": session_id, "command": command, "workdir": workdir, "timeout": timeout},
            ) as response:
                if response.status_code != 200:
                    await response.aread()
                    response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    item = json.loads(line)
                    if item.get("type") == "output":
                        chunk = item.get("chunk", "")
                        stream = item.get("stream", "stdout")
                        events.append({"stream": stream, "chunk": chunk})
                        (stdout if stream == "stdout" else stderr).append(chunk)
                        if on_output is not None:
                            await on_output(stream, chunk)
                    elif item.get("type") == "result":
                        return {"exit_code": item.get("exit_code", 1), "stdout": "".join(stdout), "stderr": "".join(stderr), "events": events, "workdir": item.get("workdir")}
                    elif item.get("type") == "error":
                        raise RuntimeError(item.get("message", "sandbox execution failed"))
        raise RuntimeError("sandbox execution ended without result")

    async def read_artifact(self, *, tenant_id: str, owner_id: str, session_id: str, path: str) -> bytes:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/v1/read-output",
                json={"tenant_id": tenant_id, "owner_id": owner_id, "session_id": session_id, "path": path},
            )
            if response.status_code == 404:
                raise FileNotFoundError(path)
            response.raise_for_status()
            return response.content

    async def write_work_file(
        self,
        *,
        tenant_id: str,
        owner_id: str,
        session_id: str,
        path: str,
        content: str | bytes,
        mode: int | None = None,
    ) -> str:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            payload: dict = {
                "tenant_id": tenant_id,
                "owner_id": owner_id,
                "session_id": session_id,
                "path": path,
            }
            if isinstance(content, bytes):
                payload["content_base64"] = base64.b64encode(content).decode("ascii")
            else:
                payload["content"] = content
            if mode is not None:
                payload["mode"] = mode
            response = await client.post(
                f"{self.base_url}/v1/write-work-file",
                json=payload,
            )
            response.raise_for_status()
            return str(response.json()["path"])

    async def read_work_file(
        self,
        *,
        tenant_id: str,
        owner_id: str,
        session_id: str,
        path: str,
    ) -> bytes:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/v1/read-work-file",
                json={
                    "tenant_id": tenant_id,
                    "owner_id": owner_id,
                    "session_id": session_id,
                    "path": path,
                },
            )
            if response.status_code == 404:
                raise FileNotFoundError(path)
            response.raise_for_status()
            return response.content
