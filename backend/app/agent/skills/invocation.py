"""Parse explicit /skill requests and expand them for the Agent."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.agent.skills.loader import Skill

_SKILL_COMMAND = re.compile(
    r"^\s*/skill(?::|\s+)([a-z0-9]+(?:-[a-z0-9]+)*)(?:\s+([\s\S]*))?$"
)


class SkillInvocationError(ValueError):
    """The user supplied an invalid or unavailable /skill command."""


@dataclass
class SkillInvocation:
    slug: str
    request: str


def parse_skill_invocation(text: str) -> SkillInvocation | None:
    stripped = (text or "").strip()
    if not re.match(r"^/skill(?:[:\s]|$)", stripped):
        return None
    match = _SKILL_COMMAND.fullmatch(stripped)
    if match is None:
        raise SkillInvocationError(
            "技能指令格式应为 /skill:<name> <request>"
        )
    return SkillInvocation(
        slug=match.group(1),
        request=(match.group(2) or "").strip(),
    )


def expand_skill_invocation(
    skill: Skill,
    invocation: SkillInvocation,
    *,
    sandbox_root: str | None = None,
) -> str:
    request_text = invocation.request or "Apply this skill to the current user request."
    if sandbox_root:
        location = (
            f"Skill files are available in the sandbox work directory at `{sandbox_root}`. "
            "Resolve relative references against that directory and use absolute paths in tool calls."
        )
    elif skill.resources:
        location = (
            "Use `read_skill_file` with this skill name and an exact resource path "
            "to read bundled references."
        )
    else:
        location = "This skill has no bundled resource files."
    return (
        f'<skill name="{skill.name}">\n'
        f"{skill.instructions}\n\n"
        f"{location}\n"
        "</skill>\n\n"
        f"{request_text}"
    )
