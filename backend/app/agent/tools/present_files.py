"""Publish final session outputs as durable Artoo artifacts."""

from __future__ import annotations

from typing import Any

from app.agent.tools.base import BaseTool, ToolContext, ToolResult


class PresentFilesTool(BaseTool):
    accepts_context = True
    read_only = False

    def __init__(self, sandbox_client, artifact_service) -> None:
        self.sandbox_client = sandbox_client
        self.artifact_service = artifact_service

    @property
    def name(self) -> str:
        return "present_files"

    @property
    def description(self) -> str:
        return (
            "Publish files from the current session's outputs directory for user "
            "download. Bash must write the file to ../outputs/<name>; pass "
            "outputs/<name> here. A ./outputs directory inside work is not valid."
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {"paths": {"type": "array", "items": {"type": "string"}}},
            "required": ["paths"],
        }

    async def execute(self, args: dict[str, Any], ctx: ToolContext | None = None) -> ToolResult:
        if ctx is None or not ctx.tenant_id or not ctx.subject_id or not ctx.session_id:
            return ToolResult(success=False, error="identity/session is required")
        paths = args.get("paths") or []
        if not isinstance(paths, list) or not paths:
            return ToolResult(success=False, error="paths must be a non-empty array")
        published = []
        for raw in paths:
            path = str(raw).replace("\\", "/")
            marker = f"/sessions/{ctx.session_id}/outputs/"
            if "/sessions/" in path:
                normalized_session = path.split("/sessions/", 1)[1].split("/", 1)[0]
                if normalized_session != ctx.session_id:
                    return ToolResult(success=False, error="artifact path must belong to current session outputs")
            if not (path.startswith("outputs/") or marker in path):
                return ToolResult(
                    success=False,
                    error=(
                        "artifact path must use outputs/<name>. Bash must write the "
                        "file to ../outputs/<name>; ./outputs inside work is not the "
                        "session output directory"
                    ),
                )
            name = (
                path.removeprefix("outputs/")
                if path.startswith("outputs/")
                else path.rsplit("/", 1)[-1]
            )
            try:
                data = await self.sandbox_client.read_artifact(
                    tenant_id=ctx.tenant_id,
                    owner_id=ctx.subject_id,
                    session_id=ctx.session_id,
                    path=path,
                )
            except FileNotFoundError:
                return ToolResult(
                    success=False,
                    error=(
                        f"outputs/{name} does not exist in the session output "
                        "directory. Write the deliverable to "
                        f"../outputs/{name} from bash before "
                        "calling present_files; do not use ./outputs inside work"
                    ),
                )
            published.append(await self.artifact_service.publish_bytes(
                tenant_id=ctx.tenant_id,
                owner_id=ctx.subject_id,
                session_id=ctx.session_id,
                name=name,
                data=data,
            ))
        return ToolResult(
            success=True,
            output=f"Published {len(published)} file(s).",
            structured_content={
                "kind": "artifact_published",
                "data": published[0] if len(published) == 1 else {"artifacts": published},
            },
        )
