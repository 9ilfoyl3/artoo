"""Project skill packages into the current sandbox work directory."""

from __future__ import annotations

from app.agent.skills.loader import Skill
from app.agent.skills.repository import load_skill_resources


def skill_sandbox_root(skill: Skill) -> str:
    token = (skill.package_hash or "working")[:8]
    return f".artoo/skills/{skill.name}-{token}"


async def materialize_skill_in_sandbox(
    skill: Skill,
    *,
    client,
    tenant_id: str,
    owner_id: str,
    session_id: str,
) -> str:
    root = skill_sandbox_root(skill)
    await client.write_work_file(
        tenant_id=tenant_id,
        owner_id=owner_id,
        session_id=session_id,
        path=f"{root}/SKILL.md",
        content=skill.render_markdown(),
        mode=0o644,
    )
    resources = await load_skill_resources(skill)
    for resource in resources:
        await client.write_work_file(
            tenant_id=tenant_id,
            owner_id=owner_id,
            session_id=session_id,
            path=f"{root}/{resource.path}",
            content=resource.content or b"",
            mode=0o755 if resource.executable else 0o644,
        )
    return root
