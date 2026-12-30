"""Read a text resource bundled with an Agent Skill."""

from __future__ import annotations

from app.agent.skills.repository import load_skill_resource
from app.agent.skills.manager import SkillManager
from app.agent.tools.base import BaseTool, ToolResult

MAX_TEXT_RESOURCE_CHARS = 100_000


class ReadSkillFileTool(BaseTool):
    def __init__(self, skill_manager: SkillManager):
        self._skill_manager = skill_manager

    @property
    def name(self) -> str:
        return "read_skill_file"

    @property
    def description(self) -> str:
        return (
            "Read a text reference or asset bundled with a loaded skill. "
            "Use the skill's canonical name and the exact relative resource path."
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "skill_name": {
                    "type": "string",
                    "description": "Canonical skill name shown in available skills",
                },
                "path": {
                    "type": "string",
                    "description": "Resource path relative to the skill root",
                },
            },
            "required": ["skill_name", "path"],
        }

    async def execute(self, args: dict) -> ToolResult:
        skill_name = str(args.get("skill_name", "")).strip()
        path = str(args.get("path", "")).strip()
        if not skill_name or not path:
            return ToolResult(
                success=False,
                error="skill_name and path are required",
            )
        try:
            skill = self._skill_manager.load_skill(skill_name)
            resource = await load_skill_resource(skill, path)
        except (ValueError, FileNotFoundError) as exc:
            return ToolResult(success=False, error=str(exc))
        content = resource.content or b""
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            return ToolResult(
                success=False,
                error="resource is binary; use sandbox bash after loading the skill",
            )
        truncated = len(text) > MAX_TEXT_RESOURCE_CHARS
        return ToolResult(
            success=True,
            output=text[:MAX_TEXT_RESOURCE_CHARS],
            data={
                "skill_name": skill.name,
                "path": path,
                "size": len(content),
                "truncated": truncated,
            },
        )
