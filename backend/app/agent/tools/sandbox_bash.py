"""Bash tool backed by the current user's AIO sandbox."""

from __future__ import annotations

from typing import Any

from app.agent.tools.base import BaseTool, ToolContext, ToolResult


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
            "Use the current working directory for temporary files and ../outputs "
            "for final deliverables."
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

        async def on_output(stream: str, chunk: str) -> None:
            nonlocal sequence
            sequence += 1
            if ctx.progress is not None:
                await ctx.progress(
                    {
                        "phase": "output",
                        "stream": stream,
                        "chunk": chunk[:4000],
                        "sequence": sequence,
                    }
                )

        result = await self.client.exec(
            tenant_id=ctx.tenant_id,
            owner_id=ctx.subject_id,
            session_id=ctx.session_id,
            command=str(args.get("command", "")),
            workdir=str(args.get("workdir", ".")),
            timeout=float(args.get("timeout", 300)),
            on_output=on_output,
        )
        output = result.get("stdout", "")
        if result.get("stderr"):
            output += ("" if not output else "\n") + result["stderr"]
        if len(output) > 16000:
            output = output[:8000] + "\n...[truncated]...\n" + output[-8000:]
        return ToolResult(
            success=int(result.get("exit_code", 1)) == 0,
            output=output,
            data={"exit_code": result.get("exit_code", 1), "duration_ms": result.get("duration_ms", 0)},
            error="" if int(result.get("exit_code", 1)) == 0 else f"exit_code={result.get('exit_code')}",
        )
