"""Bash tool backed by the current user's AIO sandbox."""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from typing import Any

from app.agent.tools.base import BaseTool, ToolContext, ToolResult

_MODEL_OUTPUT_LIMIT_CHARS = 16_000
_MODEL_OUTPUT_EDGE_CHARS = 8_000
_PROGRESS_FLUSH_SECONDS = 0.25
_PROGRESS_FLUSH_CHARS = 2_000
_PROGRESS_EVENT_CHARS = 4_000


class SandboxBashTool(BaseTool):
    accepts_context = True
    read_only = False

    def __init__(self, client) -> None:
        self.client = client

    @property
    def name(self) -> str:
        return "bash"

    @property
    def description(self) -> str:
        return (
            "Run a shell command inside the current session's work directory. "
            "Keep temporary files in the current directory, but write final "
            "deliverables to the sibling ../outputs directory; a ./outputs directory "
            "inside work is not the delivery directory. Output beyond 16,000 "
            "characters keeps its beginning and end; the complete output is saved in "
            "the workspace and the result includes its path."
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "workdir": {"type": "string", "default": "."},
                "timeout": {"type": "number", "default": 300},
            },
            "required": ["command"],
        }

    async def execute(self, args: dict[str, Any], ctx: ToolContext | None = None) -> ToolResult:
        if ctx is None or not ctx.tenant_id or not ctx.subject_id or not ctx.session_id:
            return ToolResult(success=False, error="sandbox identity/session is required")
        if ctx.progress is not None:
            await ctx.progress({"phase": "start", "command": str(args.get("command", ""))[:200]})
        sequence = 0
        progress_buffers: dict[str, list[str]] = {"stdout": [], "stderr": []}
        pending_progress_chars = 0
        last_progress_at = time.monotonic()

        async def flush_progress() -> None:
            nonlocal pending_progress_chars, sequence, last_progress_at
            if ctx.progress is None or pending_progress_chars == 0:
                return
            for stream, chunks in progress_buffers.items():
                chunk = "".join(chunks)
                chunks.clear()
                if not chunk:
                    continue
                sequence += 1
                await ctx.progress(
                    {
                        "phase": "output",
                        "stream": stream,
                        "chunk": chunk[:_PROGRESS_EVENT_CHARS],
                        "sequence": sequence,
                    }
                )
            pending_progress_chars = 0
            last_progress_at = time.monotonic()

        async def on_output(stream: str, chunk: str) -> None:
            nonlocal pending_progress_chars
            if ctx.progress is None:
                return
            progress_buffers.setdefault(stream, []).append(chunk)
            pending_progress_chars += len(chunk)
            if (
                pending_progress_chars >= _PROGRESS_FLUSH_CHARS
                or time.monotonic() - last_progress_at >= _PROGRESS_FLUSH_SECONDS
            ):
                await flush_progress()

        try:
            result = await self.client.exec(
                tenant_id=ctx.tenant_id,
                owner_id=ctx.subject_id,
                session_id=ctx.session_id,
                command=str(args.get("command", "")),
                workdir=str(args.get("workdir", ".")),
                timeout=float(args.get("timeout", 300)),
                on_output=on_output,
            )
        finally:
            await flush_progress()

        event_output = "".join(
            str(event.get("chunk", ""))
            for event in result.get("events", [])
            if isinstance(event, dict)
        )
        if event_output:
            output = event_output
        else:
            output = result.get("stdout", "")
            if result.get("stderr"):
                output += ("" if not output else "\n") + result["stderr"]

        truncated = len(output) > _MODEL_OUTPUT_LIMIT_CHARS
        full_output_path: str | None = None
        full_output_error: str | None = None
        if truncated:
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            log_path = f".artoo/logs/bash/{timestamp}-{uuid.uuid4().hex[:12]}.log"
            try:
                full_output_path = await self.client.write_work_file(
                    tenant_id=ctx.tenant_id,
                    owner_id=ctx.subject_id,
                    session_id=ctx.session_id,
                    path=log_path,
                    content=output,
                )
            except Exception as exc:  # noqa: BLE001 - preserve command result on log failure
                full_output_error = str(exc) or type(exc).__name__
            output = (
                output[:_MODEL_OUTPUT_EDGE_CHARS]
                + "\n...[truncated]...\n"
                + output[-_MODEL_OUTPUT_EDGE_CHARS:]
            )
            if full_output_path:
                output += f"\n\n[Full output: {full_output_path}]"
            else:
                output += (
                    "\n\n[Full output could not be saved: "
                    f"{full_output_error or 'unknown error'}]"
                )

        result_data: dict[str, Any] = {
            "exit_code": result.get("exit_code", 1),
            "duration_ms": result.get("duration_ms", 0),
            "truncated": truncated,
        }
        if full_output_path:
            result_data["full_output_path"] = full_output_path
        if full_output_error:
            result_data["full_output_error"] = full_output_error

        return ToolResult(
            success=int(result.get("exit_code", 1)) == 0,
            output=output,
            data=result_data,
            error="" if int(result.get("exit_code", 1)) == 0 else f"exit_code={result.get('exit_code')}",
        )
