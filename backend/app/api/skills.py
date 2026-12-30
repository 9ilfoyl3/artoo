"""User-owned Agent Skills management and package import/export."""

from __future__ import annotations

import io
import json
import logging
import re
import uuid
import zipfile
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete as sql_delete
from sqlalchemy import select

from app.agent.skills import SkillManager, default_skill_dirs
from app.agent.skills.importer import (
    ImportedSkillPackage,
    SkillImportConflictError,
    SkillImportError,
    download_skill_package,
    extract_skill_source,
    preview_skill_source,
)
from app.agent.skills.loader import SkillResource
from app.agent.skills.repository import (
    load_user_custom_skills,
    skill_slug_for_row,
)
from app.agent.skills.standard import (
    SkillFormatError,
    package_hash,
    render_skill_markdown,
    validate_skill_description,
    validate_skill_slug,
)
from app.api.deps import require_member
from app.api.agent_config import get_effective_preset_config
from app.auth.identity import IdentityContext
from app.schema.db import CustomSkill, CustomSkillFile
from app.storage.database import async_session

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/skills", tags=["Skills"])

_DISPLAY_NAME_MAX = 100
_INSTRUCTIONS_MAX = 200_000
_RESERVED_SLUGS = {
    "system",
    "default",
    "internal",
    "core",
    "base",
    "root",
    "admin",
    "read-skill",
    "read-skill-file",
    "read-attachment",
    "search-knowledge",
    "list-documents",
    "read-document",
    "todo-write",
    "web-search",
}


class SkillResourceResponse(BaseModel):
    path: str
    size: int
    executable: bool
    content_type: str


class AvailableSkillResponse(BaseModel):
    slug: str
    name: str
    description: str
    source: str
    disable_model_invocation: bool
    resource_count: int


class CustomSkillCreate(BaseModel):
    name: str
    slug: str | None = None
    description: str
    instructions: str
    enabled: bool = True
    disable_model_invocation: bool = False
    manifest: dict = Field(default_factory=dict)


class CustomSkillUpdate(BaseModel):
    name: str | None = None
    slug: str | None = None
    description: str | None = None
    instructions: str | None = None
    enabled: bool | None = None
    disable_model_invocation: bool | None = None
    manifest: dict | None = None


class SkillGenerateRequest(BaseModel):
    instruction: str


class SkillImportRequest(BaseModel):
    url: str
    entry_path: str | None = None
    enabled: bool = False


class SkillImportPreviewRequest(BaseModel):
    url: str


class SkillImportPreviewItem(BaseModel):
    path: str
    slug: str | None
    name: str | None
    description: str | None
    valid: bool
    error: str | None
    resource_count: int
    disable_model_invocation: bool


class SkillImportPreviewResponse(BaseModel):
    source_url: str
    resolved_url: str
    archive_sha256: str
    items: list[SkillImportPreviewItem]


class SkillImportBatchRequest(BaseModel):
    url: str
    paths: list[str] = Field(min_length=1)
    archive_sha256: str | None = None
    enabled: bool = False


class CustomSkillResponse(BaseModel):
    id: str
    name: str
    slug: str
    description: str
    instructions: str
    enabled: bool
    disable_model_invocation: bool
    source_url: str | None
    package_hash: str | None
    manifest: dict
    resources: list[SkillResourceResponse]
    created_at: str
    updated_at: str


class SkillImportBatchItem(BaseModel):
    path: str
    status: str
    slug: str | None
    name: str | None
    error: str | None
    skill: CustomSkillResponse | None = None


class SkillImportBatchResponse(BaseModel):
    imported: int
    skipped: int
    failed: int
    archive_sha256: str
    items: list[SkillImportBatchItem]


def _derived_slug(name: str) -> str:
    candidate = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if candidate and len(candidate) <= 64:
        try:
            return validate_skill_slug(candidate)
        except SkillFormatError:
            pass
    return f"custom-{uuid.uuid4().hex[:8]}"


def _manifest_with_display_name(manifest: dict | None, name: str) -> dict:
    value = dict(manifest or {})
    metadata = value.get("metadata")
    metadata = dict(metadata) if isinstance(metadata, dict) else {}
    metadata["display-name"] = name
    value["metadata"] = metadata
    return value


def _rendered_markdown(
    *,
    row: CustomSkill,
    resources: list[tuple[str, bytes]],
) -> str:
    return render_skill_markdown(
        slug=skill_slug_for_row(row),
        description=row.description,
        instructions=row.instructions,
        manifest=_manifest_with_display_name(row.manifest, row.name),
        disable_model_invocation=row.disable_model_invocation,
    )


def _to_response(
    skill: CustomSkill,
    resources: list[CustomSkillFile] | list[SkillResource] | None = None,
) -> CustomSkillResponse:
    resource_items = resources or []
    return CustomSkillResponse(
        id=skill.id,
        name=skill.name,
        slug=skill_slug_for_row(skill),
        description=skill.description,
        instructions=skill.instructions,
        enabled=skill.enabled,
        disable_model_invocation=skill.disable_model_invocation,
        source_url=skill.source_url,
        package_hash=skill.package_hash,
        manifest=skill.manifest or {},
        resources=[
            SkillResourceResponse(
                path=item.path,
                size=item.size,
                executable=item.executable,
                content_type=item.content_type,
            )
            for item in resource_items
        ],
        created_at=skill.created_at.isoformat() if skill.created_at else "",
        updated_at=skill.updated_at.isoformat() if skill.updated_at else "",
    )


def _validate(
    *,
    name: str,
    slug: str,
    description: str,
    instructions: str,
) -> None:
    display_name = (name or "").strip()
    if not display_name:
        raise HTTPException(status_code=422, detail="技能显示名称不能为空")
    if len(display_name) > _DISPLAY_NAME_MAX:
        raise HTTPException(
            status_code=422,
            detail=f"技能显示名称不能超过 {_DISPLAY_NAME_MAX} 个字符",
        )
    try:
        validate_skill_slug(slug)
        validate_skill_description(description)
    except SkillFormatError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if slug in _RESERVED_SLUGS:
        raise HTTPException(status_code=422, detail=f"「{slug}」是保留名称")
    body = (instructions or "").strip()
    if not body:
        raise HTTPException(status_code=422, detail="技能指令内容不能为空")
    if len(body) > _INSTRUCTIONS_MAX:
        raise HTTPException(
            status_code=422,
            detail=f"技能指令不能超过 {_INSTRUCTIONS_MAX} 个字符",
        )


async def _ensure_slug_available(
    session,
    *,
    owner_user_id: str,
    slug: str,
    exclude_id: str | None = None,
) -> None:
    builtin_manager = SkillManager(skill_dirs=default_skill_dirs())
    builtin_names = {
        item.name
        for item in builtin_manager.get_all_metadata(include_manual_only=True)
    }
    if slug in builtin_names:
        raise HTTPException(status_code=409, detail="技能标识与平台内置技能冲突")
    query = select(CustomSkill).where(
        CustomSkill.owner_user_id == owner_user_id,
        CustomSkill.slug == slug,
    )
    if exclude_id:
        query = query.where(CustomSkill.id != exclude_id)
    if (await session.execute(query)).scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="已存在同名技能标识")


async def _get_owned_or_404(
    session,
    skill_id: str,
    identity: IdentityContext,
) -> CustomSkill:
    result = await session.execute(select(CustomSkill).where(CustomSkill.id == skill_id))
    skill = result.scalar_one_or_none()
    subject = identity.acting_subject_id
    if skill is None or subject is None or skill.owner_user_id != subject:
        raise HTTPException(status_code=404, detail="技能不存在")
    return skill


async def _resource_rows(session, skill_id: str) -> list[CustomSkillFile]:
    return list(
        (
            await session.execute(
                select(CustomSkillFile)
                .where(CustomSkillFile.skill_id == skill_id)
                .order_by(CustomSkillFile.path.asc())
            )
        ).scalars().all()
    )


async def _save_imported_package(
    package: ImportedSkillPackage,
    *,
    source_url: str,
    identity: IdentityContext,
    subject: str,
    enabled: bool,
) -> CustomSkillResponse:
    metadata = package.metadata
    _validate(
        name=metadata.display_name,
        slug=metadata.slug,
        description=metadata.description,
        instructions=metadata.instructions,
    )
    manifest = _manifest_with_display_name(
        metadata.manifest,
        metadata.display_name,
    )
    async with async_session() as session:
        await _ensure_slug_available(
            session,
            owner_user_id=subject,
            slug=metadata.slug,
        )
        skill = CustomSkill(
            id=str(uuid.uuid4()),
            owner_user_id=subject,
            tenant_id=identity.tenant_id,
            name=metadata.display_name,
            slug=metadata.slug,
            description=metadata.description,
            instructions=metadata.instructions,
            enabled=enabled,
            disable_model_invocation=metadata.disable_model_invocation,
            source_url=source_url,
            package_hash=package.package_hash,
            manifest=manifest,
        )
        session.add(skill)
        for resource in package.resources:
            session.add(
                CustomSkillFile(
                    id=str(uuid.uuid4()),
                    skill_id=skill.id,
                    tenant_id=identity.tenant_id,
                    path=resource.path,
                    content=resource.content or b"",
                    size=resource.size,
                    executable=resource.executable,
                    content_type=resource.content_type,
                )
            )
        await session.commit()
        await session.refresh(skill)
        return _to_response(skill, package.resources)


@router.post("/generate")
async def generate_skill(
    data: SkillGenerateRequest,
    _identity: IdentityContext = Depends(require_member()),
):
    from app.api.chat import _get_llm_for_request

    instruction = (data.instruction or "").strip()
    if not instruction:
        raise HTTPException(status_code=400, detail="请描述你想要的技能")
    llm, _, _ = await _get_llm_for_request(None)

    meta_system = (
        "你是一名 Agent 技能设计助手。请把用户描述设计成符合 Agent Skills 规范的技能。"
        "只输出一个 JSON 对象，不要代码块或解释。\n"
        '{"slug":"lowercase-hyphen-name",'
        '"name":"面向用户的简短显示名",'
        '"description":"说明能力和触发时机，最多 1024 字符",'
        '"instructions":"Markdown 格式的完整操作指南"}\n'
        "要求：slug 只含小写字母、数字和单连字符，最多 64 字符；"
        "description 同时说明做什么以及何时使用；"
        "instructions 聚焦该技能特有的步骤、约束和输出结构，不假设用户描述之外的工具权限，"
        "不编造平台不具备的能力，使用与用户描述一致的语言。"
    )
    meta_user = f"【用户描述】\n{instruction}"
    try:
        raw = await llm.generate(
            [
                {"role": "system", "content": meta_system},
                {"role": "user", "content": meta_user},
            ],
            temperature=0.7,
        )
    except Exception as exc:  # noqa: BLE001 - surface provider failure to the editor
        logger.exception("AI 生成技能失败")
        raise HTTPException(status_code=502, detail=f"AI 生成失败：{exc}") from exc

    parsed = _parse_skill_json(raw or "")
    if parsed is None:
        raise HTTPException(status_code=502, detail="AI 返回格式异常，请重试")
    name = str(parsed.get("name", "")).strip()[:_DISPLAY_NAME_MAX]
    raw_slug = str(parsed.get("slug", "")).strip()
    try:
        slug = validate_skill_slug(raw_slug)
    except SkillFormatError:
        slug = _derived_slug(name)
    description = str(parsed.get("description", "")).strip()
    instructions = str(parsed.get("instructions", "")).strip()
    try:
        description = validate_skill_description(description)
    except SkillFormatError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    instructions = instructions[:_INSTRUCTIONS_MAX]
    if not (name and instructions):
        raise HTTPException(status_code=502, detail="AI 返回内容不完整，请重试")
    return {
        "name": name,
        "slug": slug,
        "description": description,
        "instructions": instructions,
    }


def _parse_skill_json(raw: str) -> dict | None:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    candidates = [text]
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(value, dict):
            return value
    return None


@router.get("", response_model=list[CustomSkillResponse])
async def list_skills(identity: IdentityContext = Depends(require_member())):
    subject = identity.acting_subject_id
    if subject is None:
        return []
    async with async_session() as session:
        rows = (
            await session.execute(
                select(CustomSkill)
                .where(CustomSkill.owner_user_id == subject)
                .order_by(CustomSkill.created_at.desc())
            )
        ).scalars().all()
        resources_by_skill: dict[str, list[CustomSkillFile]] = {}
        if rows:
            resource_rows = (
                await session.execute(
                    select(CustomSkillFile)
                    .where(CustomSkillFile.skill_id.in_([row.id for row in rows]))
                    .order_by(CustomSkillFile.path.asc())
                )
            ).scalars().all()
            for resource in resource_rows:
                resources_by_skill.setdefault(resource.skill_id, []).append(resource)
    return [_to_response(row, resources_by_skill.get(row.id, [])) for row in rows]


@router.get("/available", response_model=list[AvailableSkillResponse])
async def available_skills(
    preset_id: str | None = None,
    identity: IdentityContext = Depends(require_member()),
):
    preset_cfg = await get_effective_preset_config(preset_id, identity)
    manager = SkillManager(
        skill_dirs=default_skill_dirs(),
        allowed_skills=preset_cfg.get("allowed_skills"),
        extra_skills=await load_user_custom_skills(identity.acting_subject_id),
    )
    return [
        AvailableSkillResponse(
            slug=item.name,
            name=item.display_name,
            description=item.description,
            source=item.source,
            disable_model_invocation=item.disable_model_invocation,
            resource_count=item.resource_count,
        )
        for item in manager.get_all_metadata(include_manual_only=True)
    ]


@router.post("", response_model=CustomSkillResponse, status_code=201)
async def create_skill(
    data: CustomSkillCreate,
    identity: IdentityContext = Depends(require_member()),
):
    slug = data.slug.strip() if data.slug else _derived_slug(data.name)
    _validate(
        name=data.name,
        slug=slug,
        description=data.description,
        instructions=data.instructions,
    )
    subject = identity.acting_subject_id
    if subject is None:
        raise HTTPException(status_code=403, detail="当前身份无法创建个人技能")
    manifest = _manifest_with_display_name(data.manifest, data.name.strip())
    async with async_session() as session:
        await _ensure_slug_available(
            session,
            owner_user_id=subject,
            slug=slug,
        )
        skill = CustomSkill(
            id=str(uuid.uuid4()),
            owner_user_id=subject,
            tenant_id=identity.tenant_id,
            name=data.name.strip(),
            slug=slug,
            description=data.description.strip(),
            instructions=data.instructions,
            enabled=data.enabled,
            disable_model_invocation=data.disable_model_invocation,
            manifest=manifest,
        )
        skill.package_hash = package_hash(_rendered_markdown(row=skill, resources=[]), [])
        session.add(skill)
        await session.commit()
        await session.refresh(skill)
        return _to_response(skill)


@router.post("/import-url", response_model=CustomSkillResponse, status_code=201)
async def import_skill_from_url(
    data: SkillImportRequest,
    identity: IdentityContext = Depends(require_member()),
):
    subject = identity.acting_subject_id
    if subject is None:
        raise HTTPException(status_code=403, detail="当前身份无法导入个人技能")
    try:
        package = await download_skill_package(
            data.url,
            entry_path=data.entry_path,
        )
    except SkillImportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await _save_imported_package(
        package,
        source_url=data.url.strip(),
        identity=identity,
        subject=subject,
        enabled=data.enabled,
    )


@router.post("/import-url/preview", response_model=SkillImportPreviewResponse)
async def preview_skill_import(
    data: SkillImportPreviewRequest,
    identity: IdentityContext = Depends(require_member()),
):
    try:
        preview = await preview_skill_source(data.url)
    except SkillImportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    builtin_manager = SkillManager(skill_dirs=default_skill_dirs())
    builtin_slugs = {
        item.name
        for item in builtin_manager.get_all_metadata(include_manual_only=True)
    }
    subject = identity.acting_subject_id
    existing_slugs: set[str] = set()
    if subject:
        async with async_session() as session:
            rows = (
                await session.execute(
                    select(CustomSkill.slug).where(
                        CustomSkill.owner_user_id == subject
                    )
                )
            ).scalars().all()
            existing_slugs = {slug for slug in rows if slug}

    seen_slugs: set[str] = set()
    items: list[SkillImportPreviewItem] = []
    for item in preview.packages:
        metadata = item.metadata
        error = item.error
        if metadata is not None and error is None:
            if metadata.slug in builtin_slugs:
                error = "技能标识与平台内置技能冲突"
            elif metadata.slug in existing_slugs:
                error = "已存在同名技能标识"
            elif metadata.slug in seen_slugs:
                error = "当前来源中重复出现同一技能标识"
        if metadata is not None:
            seen_slugs.add(metadata.slug)
        items.append(
            SkillImportPreviewItem(
                path=item.path,
                slug=metadata.slug if metadata else None,
                name=metadata.display_name if metadata else None,
                description=metadata.description if metadata else None,
                valid=metadata is not None and error is None,
                error=error,
                resource_count=item.resource_count,
                disable_model_invocation=(
                    metadata.disable_model_invocation if metadata else False
                ),
            )
        )
    return SkillImportPreviewResponse(
        source_url=preview.source_url,
        resolved_url=preview.resolved_url,
        archive_sha256=preview.archive_sha256,
        items=items,
    )


@router.post("/import-url/batch", response_model=SkillImportBatchResponse)
async def import_skill_batch(
    data: SkillImportBatchRequest,
    identity: IdentityContext = Depends(require_member()),
):
    subject = identity.acting_subject_id
    if subject is None:
        raise HTTPException(status_code=403, detail="当前身份无法导入个人技能")
    try:
        collection = await extract_skill_source(
            data.url,
            data.paths,
            expected_archive_sha256=data.archive_sha256,
        )
    except SkillImportConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SkillImportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    results: list[SkillImportBatchItem] = []
    imported = skipped = failed = 0
    for candidate in collection.packages:
        package = candidate.package
        if package is None:
            failed += 1
            results.append(
                SkillImportBatchItem(
                    path=candidate.path,
                    status="failed",
                    slug=None,
                    name=None,
                    error=candidate.error or "技能格式无效",
                )
            )
            continue
        try:
            saved = await _save_imported_package(
                package,
                source_url=data.url.strip(),
                identity=identity,
                subject=subject,
                enabled=data.enabled,
            )
        except HTTPException as exc:
            status = "skipped" if exc.status_code == 409 else "failed"
            if status == "skipped":
                skipped += 1
            else:
                failed += 1
            results.append(
                SkillImportBatchItem(
                    path=candidate.path,
                    status=status,
                    slug=package.metadata.slug,
                    name=package.metadata.display_name,
                    error=str(exc.detail),
                )
            )
            continue
        except Exception as exc:  # noqa: BLE001 - one package failure must not stop the batch
            logger.exception("批量导入技能失败: %s", candidate.path)
            failed += 1
            results.append(
                SkillImportBatchItem(
                    path=candidate.path,
                    status="failed",
                    slug=package.metadata.slug,
                    name=package.metadata.display_name,
                    error=str(exc) or type(exc).__name__,
                )
            )
            continue
        imported += 1
        results.append(
            SkillImportBatchItem(
                path=candidate.path,
                status="imported",
                slug=package.metadata.slug,
                name=package.metadata.display_name,
                error=None,
                skill=saved,
            )
        )
    return SkillImportBatchResponse(
        imported=imported,
        skipped=skipped,
        failed=failed,
        archive_sha256=collection.archive_sha256,
        items=results,
    )


@router.get("/{skill_id}/export")
async def export_skill(
    skill_id: str,
    identity: IdentityContext = Depends(require_member()),
):
    async with async_session() as session:
        skill = await _get_owned_or_404(session, skill_id, identity)
        resources = await _resource_rows(session, skill_id)
    slug = skill_slug_for_row(skill)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{slug}/SKILL.md", _rendered_markdown(
            row=skill,
            resources=[(item.path, item.content) for item in resources],
        ))
        for resource in resources:
            info = zipfile.ZipInfo(f"{slug}/{resource.path}")
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if resource.executable else 0o644) << 16
            archive.writestr(info, resource.content)
    filename = f"{slug}.zip"
    return Response(
        content=output.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"
        },
    )


@router.put("/{skill_id}", response_model=CustomSkillResponse)
async def update_skill(
    skill_id: str,
    data: CustomSkillUpdate,
    identity: IdentityContext = Depends(require_member()),
):
    async with async_session() as session:
        skill = await _get_owned_or_404(session, skill_id, identity)
        slug = data.slug.strip() if data.slug is not None else skill_slug_for_row(skill)
        new_name = data.name.strip() if data.name is not None else skill.name
        new_desc = data.description.strip() if data.description is not None else skill.description
        new_inst = data.instructions if data.instructions is not None else skill.instructions
        _validate(
            name=new_name,
            slug=slug,
            description=new_desc,
            instructions=new_inst,
        )
        await _ensure_slug_available(
            session,
            owner_user_id=skill.owner_user_id or "",
            slug=slug,
            exclude_id=skill.id,
        )
        resources = await _resource_rows(session, skill_id)
        skill.name = new_name
        skill.slug = slug
        skill.description = new_desc
        skill.instructions = new_inst
        if data.enabled is not None:
            skill.enabled = data.enabled
        if data.disable_model_invocation is not None:
            skill.disable_model_invocation = data.disable_model_invocation
        if data.manifest is not None:
            skill.manifest = _manifest_with_display_name(data.manifest, new_name)
        elif skill.manifest:
            skill.manifest = _manifest_with_display_name(skill.manifest, new_name)
        skill.package_hash = package_hash(
            _rendered_markdown(
                row=skill,
                resources=[(item.path, item.content) for item in resources],
            ),
            [(item.path, item.content) for item in resources],
        )
        await session.commit()
        await session.refresh(skill)
        return _to_response(skill, resources)


@router.delete("/{skill_id}", status_code=204)
async def delete_skill(
    skill_id: str,
    identity: IdentityContext = Depends(require_member()),
):
    async with async_session() as session:
        skill = await _get_owned_or_404(session, skill_id, identity)
        await session.execute(
            sql_delete(CustomSkillFile).where(CustomSkillFile.skill_id == skill.id)
        )
        await session.delete(skill)
        await session.commit()
