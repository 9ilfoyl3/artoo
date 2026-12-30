"""read_skill 工具 - LLM 按需读取技能指令（Level 2 加载）"""

from app.agent.skills.materialize import materialize_skill_in_sandbox
from app.agent.skills.manager import SkillManager
from app.agent.tools.base import BaseTool, ToolContext, ToolResult


class ReadSkillTool(BaseTool):
    """读取技能内容工具 - 允许 Agent 按需加载技能的完整指令"""

    accepts_context = True

    def __init__(self, skill_manager: SkillManager, sandbox_client=None):
        self._skill_manager = skill_manager
        self._sandbox_client = sandbox_client

    @property
    def name(self) -> str:
        return "read_skill"

    @property
    def description(self) -> str:
        return (
            "按需读取技能的完整指令内容。当用户请求匹配某个可用技能的描述时，"
            "调用此工具加载该技能的详细操作指南。"
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "skill_name": {
                    "type": "string",
                    "description": "要读取的技能名称",
                },
            },
            "required": ["skill_name"],
        }

    async def execute(self, args: dict, ctx: ToolContext | None = None) -> ToolResult:
        skill_name = args.get("skill_name", "")
        if not skill_name:
            return ToolResult(
                success=False,
                error="skill_name 参数不能为空",
            )

        try:
            skill = self._skill_manager.load_skill(skill_name)
        except ValueError as e:
            return ToolResult(
                success=False,
                error=str(e),
            )

        output_parts = [skill.instructions]
        resources = skill.resources or []
        if resources:
            output_parts.append(
                "## Skill resources\n"
                + "\n".join(f"- `{resource.path}`" for resource in resources)
            )
        if (
            self._sandbox_client is not None
            and ctx is not None
            and ctx.tenant_id
            and ctx.subject_id
            and ctx.session_id
        ):
            try:
                root = await materialize_skill_in_sandbox(
                    skill,
                    client=self._sandbox_client,
                    tenant_id=ctx.tenant_id,
                    owner_id=ctx.subject_id,
                    session_id=ctx.session_id,
                )
                output_parts.append(
                    f"Skill files are available in the sandbox work directory at `{root}`. "
                    "Use absolute paths in tool calls and resolve references relative to that directory."
                )
            except Exception as exc:  # noqa: BLE001 - preserve instructions when file projection fails
                output_parts.append(
                    f"Skill file projection failed: {str(exc) or type(exc).__name__}"
                )
        elif resources:
            output_parts.append(
                "Use `read_skill_file` with this skill name and a resource path to read references."
            )

        return ToolResult(
            success=True,
            output="\n\n".join(output_parts),
            data={
                "skill_name": skill.name,
                "description": skill.description,
                "resource_count": len(resources),
            },
        )
