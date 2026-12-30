"""Return a sandbox workspace image as a real tool image result."""

from __future__ import annotations

from typing import Any

from app.agent.tools.base import BaseTool, ToolContext, ToolImage, ToolResult

_MAX_IMAGE_BYTES = 10 * 1024 * 1024


def _detect_image_mime(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


class ViewImageTool(BaseTool):
    """Let the model inspect an image file created inside the sandbox."""

    accepts_context = True
    read_only = True

    def __init__(self, sandbox_client) -> None:
        self.client = sandbox_client

    @property
    def name(self) -> str:
        return "view_image"

    @property
    def description(self) -> str:
        return (
            "Read a PNG, JPEG, GIF, or WebP file from the current session's work "
            "directory and return it as an image result for inspection. Use this on "
            "screenshots or rendered previews created by bash. Image-capable models "
            "receive the image; other models receive an explicit omission note."
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": (
                        "Image path relative to the session work directory, such as "
                        ".artoo/previews/page-1.png"
                    ),
                }
            },
            "required": ["path"],
        }

    async def execute(
        self,
        args: dict[str, Any],
        ctx: ToolContext | None = None,
    ) -> ToolResult:
        if ctx is None or not ctx.tenant_id or not ctx.subject_id or not ctx.session_id:
            return ToolResult(success=False, error="sandbox identity/session is required")
        path = str(args.get("path") or "").strip()
        if not path:
            return ToolResult(success=False, error="path is required")
        try:
            data = await self.client.read_work_file(
                tenant_id=ctx.tenant_id,
                owner_id=ctx.subject_id,
                session_id=ctx.session_id,
                path=path,
            )
        except FileNotFoundError:
            return ToolResult(
                success=False,
                error=f"image file not found in the work directory: {path}",
            )
        if len(data) > _MAX_IMAGE_BYTES:
            return ToolResult(
                success=False,
                error=(
                    f"image is too large to return ({len(data)} bytes; "
                    f"limit is {_MAX_IMAGE_BYTES} bytes)"
                ),
            )
        mime_type = _detect_image_mime(data)
        if mime_type is None:
            return ToolResult(
                success=False,
                error="unsupported image format; expected PNG, JPEG, GIF, or WebP",
            )
        return ToolResult(
            success=True,
            output=(
                f"Image result: {path} ({mime_type}, {len(data)} bytes). "
                "Use the returned image to inspect the real preview."
            ),
            images=[ToolImage(data=data, mime_type=mime_type, name=path)],
        )
