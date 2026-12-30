"""Persistence adapters that expose custom skills to the Agent runtime."""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select

from app.agent.skills.loader import Skill, SkillResource
from app.agent.skills.standard import package_hash, render_skill_markdown
from app.schema.db import CustomSkill, CustomSkillFile
from app.storage.database import async_session


def legacy_skill_slug(skill_id: str) -> str:
    compact = skill_id.replace("-", "").lower()
    suffix = compact or "unknown"
    return f"legacy-skill-{suffix}"[:64]


def skill_slug_for_row(row: CustomSkill) -> str:
    return (row.slug or "").strip() or legacy_skill_slug(row.id)


def _manifest_for_row(row: CustomSkill) -> dict:
    manifest = dict(row.manifest or {})
    metadata = manifest.get("metadata")
    metadata = dict(metadata) if isinstance(metadata, dict) else {}
    metadata.setdefault("display-name", row.name)
    manifest["metadata"] = metadata
    return manifest


def _package_hash_for_row(
    row: CustomSkill,
    resources: list[SkillResource],
) -> str:
    if row.package_hash:
        return row.package_hash
    rendered = render_skill_markdown(
        slug=skill_slug_for_row(row),
        description=row.description,
        instructions=row.instructions,
        manifest=_manifest_for_row(row),
        disable_model_invocation=row.disable_model_invocation,
    )
    return package_hash(rendered, [(resource.path, b"") for resource in resources])


def _skill_from_row(
    row: CustomSkill,
    resources: list[SkillResource],
) -> Skill:
    return Skill(
        name=skill_slug_for_row(row),
        display_name=row.name,
        description=row.description,
        instructions=row.instructions,
        base_path="",
        resources=resources,
        manifest=_manifest_for_row(row),
        disable_model_invocation=row.disable_model_invocation,
        source="user",
        package_id=row.id,
        package_hash=_package_hash_for_row(row, resources),
    )


async def load_user_custom_skills(owner_user_id: str | None) -> list[Skill]:
    if not owner_user_id:
        return []
    async with async_session() as session:
        rows = (
            await session.execute(
                select(CustomSkill)
                .where(
                    CustomSkill.owner_user_id == owner_user_id,
                    CustomSkill.enabled == True,  # noqa: E712
                )
                .order_by(CustomSkill.created_at.asc())
            )
        ).scalars().all()
        if not rows:
            return []
        file_rows = (
            await session.execute(
                select(
                    CustomSkillFile.skill_id,
                    CustomSkillFile.path,
                    CustomSkillFile.size,
                    CustomSkillFile.executable,
                    CustomSkillFile.content_type,
                ).where(
                    CustomSkillFile.skill_id.in_([row.id for row in rows])
                )
            )
        ).all()

    by_skill: dict[str, list[SkillResource]] = defaultdict(list)
    for skill_id, path, size, executable, content_type in file_rows:
        by_skill[skill_id].append(
            SkillResource(
                path=path,
                size=size,
                executable=executable,
                content_type=content_type,
                content=None,
            )
        )
    return [_skill_from_row(row, by_skill[row.id]) for row in rows]


async def load_skill_resources(skill: Skill) -> list[SkillResource]:
    if not skill.package_id:
        return list(skill.resources or [])
    async with async_session() as session:
        rows = (
            await session.execute(
                select(CustomSkillFile)
                .where(CustomSkillFile.skill_id == skill.package_id)
                .order_by(CustomSkillFile.path.asc())
            )
        ).scalars().all()
    return [
        SkillResource(
            path=row.path,
            size=row.size,
            executable=row.executable,
            content_type=row.content_type,
            content=row.content,
        )
        for row in rows
    ]


async def load_skill_resource(skill: Skill, path: str) -> SkillResource:
    if not skill.package_id:
        for resource in skill.resources or []:
            if resource.path == path:
                return resource
        raise FileNotFoundError(path)
    async with async_session() as session:
        row = (
            await session.execute(
                select(CustomSkillFile).where(
                    CustomSkillFile.skill_id == skill.package_id,
                    CustomSkillFile.path == path,
                )
            )
        ).scalar_one_or_none()
    if row is None:
        raise FileNotFoundError(path)
    return SkillResource(
        path=row.path,
        size=row.size,
        executable=row.executable,
        content_type=row.content_type,
        content=row.content,
    )
