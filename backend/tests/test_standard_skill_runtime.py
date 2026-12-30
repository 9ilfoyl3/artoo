from __future__ import annotations

import io
import zipfile

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.agent.skills import importer
from app.agent.skills import repository
from app.agent.skills.importer import (
    ExtractedSkillCandidate,
    ExtractedSkillCollection,
    ImportedSkillPackage,
    SkillImportError,
    SkillCollectionPreview,
    SkillPackagePreview,
    _FetchedSource,
    _github_tree_archive_candidates,
    _validate_public_target,
    parse_import_payload,
)
from app.agent.skills.invocation import (
    SkillInvocation,
    SkillInvocationError,
    expand_skill_invocation,
    parse_skill_invocation,
)
from app.agent.skills.loader import Skill, SkillResource
from app.agent.skills.manager import SkillManager
from app.agent.skills.standard import (
    ParsedSkillMarkdown,
    SkillFormatError,
    parse_skill_markdown,
    render_skill_markdown,
    validate_skill_slug,
)
from app.agent.tools.read_skill import ReadSkillTool
from app.agent.tools.base import ToolContext
from app.api import skills as skills_api
from app.api import chat as chat_api
from app.auth.identity import (
    IdentityContext,
    IdentitySourceEnum,
    OperationLevelEnum,
)
from app.schema.db import (
    Base,
    ChatMessageRecord,
    ChatSession,
    CustomSkill,
    CustomSkillFile,
)


def _skill_markdown(name: str = "pdf-tools") -> str:
    return (
        "---\n"
        f"name: {name}\n"
        "description: Extract PDF tables. Use when a user needs table extraction.\n"
        "metadata:\n"
        "  display-name: PDF 工具\n"
        "disable-model-invocation: false\n"
        "---\n\n"
        "# PDF tools\n\n"
        "Read references/formats.md before running scripts/extract.py.\n"
    )


def _zip_package(entries: dict[str, bytes]) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, content in entries.items():
            archive.writestr(path, content)
    return output.getvalue()


def test_standard_skill_markdown_round_trip() -> None:
    parsed = parse_skill_markdown(_skill_markdown())

    assert parsed.slug == "pdf-tools"
    assert parsed.display_name == "PDF 工具"
    rendered = render_skill_markdown(
        slug=parsed.slug,
        description=parsed.description,
        instructions=parsed.instructions,
        manifest=parsed.manifest,
        disable_model_invocation=parsed.disable_model_invocation,
    )

    reparsed = parse_skill_markdown(rendered)
    assert reparsed == parsed
    with pytest.raises(SkillFormatError):
        validate_skill_slug("PDF_Skills")


def test_zip_import_selects_package_root_and_preserves_resources() -> None:
    archive = _zip_package(
        {
            "bundle/pdf-tools/SKILL.md": _skill_markdown().encode(),
            "bundle/pdf-tools/references/formats.md": b"# Formats\n",
            "bundle/pdf-tools/scripts/extract.py": b"#!/usr/bin/env python3\n",
            "bundle/ignored.txt": b"outside selected root",
        }
    )

    package = parse_import_payload(
        archive,
        content_type="application/zip",
        entry_path="bundle/pdf-tools",
    )

    assert package.metadata.slug == "pdf-tools"
    assert {resource.path for resource in package.resources} == {
        "references/formats.md",
        "scripts/extract.py",
    }
    assert package.package_hash


def test_zip_import_rejects_path_traversal() -> None:
    archive = _zip_package(
        {
            "SKILL.md": _skill_markdown().encode(),
            "../escape.txt": b"escape",
        }
    )

    with pytest.raises(SkillImportError, match="不安全"):
        parse_import_payload(archive, content_type="application/zip")


def test_zip_import_requires_selection_when_multiple_skills_exist() -> None:
    archive = _zip_package(
        {
            "one/SKILL.md": _skill_markdown("one-skill").encode(),
            "two/SKILL.md": _skill_markdown("two-skill").encode(),
        }
    )
    with pytest.raises(SkillImportError, match="多个技能"):
        parse_import_payload(archive, content_type="application/zip")


def test_github_tree_url_maps_to_archive_and_target_prefix() -> None:
    archive_urls, target_prefix = _github_tree_archive_candidates(
        "https://github.com/mattpocock/skills/tree/main/skills"
    )

    assert archive_urls[0].endswith(
        "/mattpocock/skills/zip/refs/heads/main"
    )
    assert target_prefix == "skills"


@pytest.mark.asyncio
async def test_github_tree_preview_discovers_nested_skills(monkeypatch) -> None:
    archive = _zip_package(
        {
            "skills-main/skills/engineering/code-review/SKILL.md": (
                _skill_markdown("code-review").encode()
            ),
            "skills-main/skills/engineering/code-review/references/rules.md": (
                b"# Rules\n"
            ),
            "skills-main/skills/productivity/teach/SKILL.md": (
                _skill_markdown("teach").encode()
            ),
            "skills-main/README.md": b"repository readme",
        }
    )

    async def fake_fetch(url: str):
        assert url == "https://github.com/mattpocock/skills/tree/main/skills"
        return _FetchedSource(
            raw=archive,
            content_type="application/zip",
            resolved_url="https://codeload.github.com/mattpocock/skills/zip/refs/heads/main",
            target_prefix="skills",
        )

    monkeypatch.setattr(importer, "_fetch_skill_source", fake_fetch)
    preview = await importer.preview_skill_source(
        "https://github.com/mattpocock/skills/tree/main/skills"
    )
    assert [item.path for item in preview.packages] == [
        "engineering/code-review",
        "productivity/teach",
    ]
    assert all(item.error is None for item in preview.packages)

    selected = await importer.extract_skill_source(
        "https://github.com/mattpocock/skills/tree/main/skills",
        ["engineering/code-review"],
        expected_archive_sha256=preview.archive_sha256,
    )
    package = selected.packages[0].package
    assert package is not None
    assert package.metadata.slug == "code-review"
    assert [item.path for item in package.resources] == ["references/rules.md"]


@pytest.mark.asyncio
async def test_skill_download_rejects_private_network_targets(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.agent.skills.importer.socket.getaddrinfo",
        lambda *args, **kwargs: [
            (2, 1, 6, "", ("127.0.0.1", 443)),
        ],
    )
    with pytest.raises(SkillImportError, match="禁止"):
        await _validate_public_target("https://example.com/SKILL.md")


def test_skill_manager_keeps_builtin_collision_and_hides_manual_only() -> None:
    builtin = Skill(
        name="pdf-tools",
        description="Built-in",
        instructions="Built-in instructions",
        base_path="/builtin/pdf-tools",
        source="builtin",
    )
    custom = Skill(
        name="pdf-tools",
        description="Custom",
        instructions="Custom instructions",
        base_path="",
        source="user",
    )
    manual = Skill(
        name="manual-tool",
        description="Manual only",
        instructions="Manual instructions",
        base_path="",
        source="user",
        disable_model_invocation=True,
    )
    manager = SkillManager(
        skill_dirs=[],
        extra_skills=[builtin, custom, manual],
    )

    metadata = manager.get_all_metadata()
    assert [item.name for item in metadata] == ["pdf-tools"]
    assert manager.load_skill("pdf-tools").description == "Built-in"
    assert manager.load_skill("manual-tool").instructions == "Manual instructions"
    assert any(item["type"] == "collision" for item in manager.diagnostics)


def test_skill_allowlist_accepts_legacy_display_name() -> None:
    skill = Skill(
        name="meeting-summarizer",
        display_name="纪要摘要师",
        description="Summaries",
        instructions="Summarize",
        base_path="",
    )
    manager = SkillManager(
        skill_dirs=[],
        allowed_skills=["纪要摘要师"],
        extra_skills=[skill],
    )

    assert [item.name for item in manager.get_all_metadata()] == [
        "meeting-summarizer"
    ]
    assert manager.load_skill("meeting-summarizer").name == "meeting-summarizer"


def test_builtin_skills_are_standard_and_discoverable() -> None:
    from app.agent.skills import default_skill_dirs

    manager = SkillManager(skill_dirs=default_skill_dirs())
    names = {item.name for item in manager.get_all_metadata()}

    assert {
        "citation-generator",
        "comparison-analyst",
        "document-analyzer",
        "meeting-summarizer",
        "table-extractor",
    } <= names
    assert manager.diagnostics == []


def test_parse_and_expand_skill_invocation() -> None:
    invocation = parse_skill_invocation("/skill:pdf-tools extract report.pdf")
    assert invocation == SkillInvocation("pdf-tools", "extract report.pdf")
    assert parse_skill_invocation("ordinary question") is None
    assert parse_skill_invocation("/skill pdf-tools extract") == SkillInvocation(
        "pdf-tools", "extract"
    )
    with pytest.raises(SkillInvocationError):
        parse_skill_invocation("/skill:")

    skill = Skill(
        name="pdf-tools",
        description="PDF",
        instructions="Read references/formats.md.",
        base_path="",
        resources=[
            SkillResource(
                path="references/formats.md",
                size=8,
                content=b"# Formats",
            )
        ],
    )
    expanded = expand_skill_invocation(
        skill,
        invocation,
        sandbox_root=".artoo/skills/pdf-tools-12345678",
    )
    assert expanded.startswith('<skill name="pdf-tools">')
    assert ".artoo/skills/pdf-tools-12345678" in expanded
    assert expanded.endswith("extract report.pdf")


@pytest.mark.asyncio
async def test_read_skill_projects_files_without_overwriting_instructions() -> None:
    class FakeSandbox:
        def __init__(self) -> None:
            self.calls = []

        async def write_work_file(self, **kwargs):
            self.calls.append(kwargs)
            return kwargs["path"]

    skill = Skill(
        name="pdf-tools",
        description="PDF",
        instructions="Read references/formats.md.",
        base_path="",
        package_hash="1234567890abcdef",
        resources=[
            SkillResource(
                path="scripts/extract.sh",
                size=4,
                executable=True,
                content_type="text/x-shellscript",
                content=b"echo",
            )
        ],
    )
    manager = SkillManager(skill_dirs=[], extra_skills=[skill])
    sandbox = FakeSandbox()
    tool = ReadSkillTool(manager, sandbox)
    ctx = ToolContext(
        tenant_id="t1",
        subject_id="u1",
        session_id="s1",
    )

    result = await tool.execute({"skill_name": "pdf-tools"}, ctx=ctx)

    assert result.success
    assert "Read references/formats.md." in result.output
    assert ".artoo/skills/pdf-tools-12345678" in result.output
    assert [call["path"] for call in sandbox.calls] == [
        ".artoo/skills/pdf-tools-12345678/SKILL.md",
        ".artoo/skills/pdf-tools-12345678/scripts/extract.sh",
    ]
    assert sandbox.calls[1]["mode"] == 0o755


@pytest.mark.asyncio
async def test_custom_skill_repository_lazy_loads_resource_content(
    tmp_path,
    monkeypatch,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/skills.db")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    monkeypatch.setattr(repository, "async_session", session_factory)
    async with session_factory() as session:
        session.add(
            CustomSkill(
                id="skill-1",
                tenant_id="t1",
                owner_user_id="u1",
                name="PDF 工具",
                slug="pdf-tools",
                description="Extract PDF tables.",
                instructions="Read references/formats.md.",
                enabled=True,
                disable_model_invocation=True,
                manifest={"metadata": {"display-name": "PDF 工具"}},
                package_hash="hash",
            )
        )
        session.add(
            CustomSkillFile(
                id="file-1",
                skill_id="skill-1",
                tenant_id="t1",
                path="references/formats.md",
                content=b"# Formats\n",
                size=10,
                executable=False,
                content_type="text/markdown",
            )
        )
        await session.commit()

    loaded = await repository.load_user_custom_skills("u1")
    assert loaded[0].name == "pdf-tools"
    assert loaded[0].display_name == "PDF 工具"
    assert loaded[0].resources[0].content is None

    resources = await repository.load_skill_resources(loaded[0])
    assert resources[0].content == b"# Formats\n"
    await engine.dispose()


@pytest.mark.asyncio
async def test_skill_api_enforces_standard_slug_and_builtin_collision(
    tmp_path,
    monkeypatch,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/api-skills.db")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    monkeypatch.setattr(skills_api, "async_session", session_factory)
    monkeypatch.setattr(repository, "async_session", session_factory)

    async def fake_preset_config(preset_id, identity):
        return {"allowed_skills": None}

    monkeypatch.setattr(
        skills_api,
        "get_effective_preset_config",
        fake_preset_config,
    )
    identity = IdentityContext(
        source=IdentitySourceEnum.JWT,
        op_level=OperationLevelEnum.TENANT,
        tenant_id="t1",
        user_id="u1",
    )

    created = await skills_api.create_skill(
        skills_api.CustomSkillCreate(
            name="合同审查",
            slug="contract-review",
            description="Review contract risks. Use for contract review.",
            instructions="Inspect clauses.",
        ),
        identity,
    )
    assert created.slug == "contract-review"
    assert created.name == "合同审查"
    assert created.manifest["metadata"]["display-name"] == "合同审查"

    listed = await skills_api.list_skills(identity)
    assert [item.id for item in listed] == [created.id]
    palette = await skills_api.available_skills(None, identity)
    palette_slugs = {item.slug for item in palette}
    assert "meeting-summarizer" in palette_slugs
    assert "contract-review" in palette_slugs
    assert next(
        item for item in palette if item.slug == "meeting-summarizer"
    ).name == "纪要摘要师"

    with pytest.raises(Exception) as collision:
        await skills_api.create_skill(
            skills_api.CustomSkillCreate(
                name="覆盖预置",
                slug="meeting-summarizer",
                description="Conflict with a built-in skill.",
                instructions="Should not be created.",
            ),
            identity,
        )
    assert getattr(collision.value, "status_code", None) == 409

    async def fake_download(url: str, entry_path: str | None = None):
        assert url == "https://example.com/pdf-tools.zip"
        return ImportedSkillPackage(
            metadata=ParsedSkillMarkdown(
                slug="pdf-tools",
                description="Extract PDF tables. Use for PDF table work.",
                instructions="Read references/formats.md.",
                display_name="PDF 工具",
                manifest={"metadata": {"display-name": "PDF 工具"}},
            ),
            resources=[
                SkillResource(
                    path="references/formats.md",
                    size=10,
                    content_type="text/markdown",
                    content=b"# Formats\n",
                )
            ],
            package_hash="package-hash",
        )

    monkeypatch.setattr(skills_api, "download_skill_package", fake_download)
    imported = await skills_api.import_skill_from_url(
        skills_api.SkillImportRequest(url="https://example.com/pdf-tools.zip"),
        identity,
    )
    assert imported.slug == "pdf-tools"
    assert imported.enabled is False
    assert imported.resources[0].path == "references/formats.md"
    exported = await skills_api.export_skill(imported.id, identity)
    with zipfile.ZipFile(io.BytesIO(exported.body)) as archive:
        assert set(archive.namelist()) == {
            "pdf-tools/SKILL.md",
            "pdf-tools/references/formats.md",
        }
        assert b"name: pdf-tools" in archive.read("pdf-tools/SKILL.md")

    await skills_api.delete_skill(created.id, identity)
    await skills_api.delete_skill(imported.id, identity)
    assert await skills_api.list_skills(identity) == []
    await engine.dispose()


@pytest.mark.asyncio
async def test_skill_api_previews_and_batch_imports_with_per_item_results(
    tmp_path,
    monkeypatch,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/batch-skills.db")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    monkeypatch.setattr(skills_api, "async_session", session_factory)
    identity = IdentityContext(
        source=IdentitySourceEnum.JWT,
        op_level=OperationLevelEnum.TENANT,
        tenant_id="t1",
        user_id="u2",
    )
    alpha_metadata = ParsedSkillMarkdown(
        slug="alpha-skill",
        description="Alpha workflow.",
        instructions="Run alpha.",
        display_name="Alpha",
    )

    async def fake_preview(url: str):
        return SkillCollectionPreview(
            source_url=url,
            resolved_url="https://example.com/archive.zip",
            archive_sha256="archive-hash",
            packages=[
                SkillPackagePreview("group/alpha", alpha_metadata, 1),
                SkillPackagePreview(
                    "group/conflict",
                    ParsedSkillMarkdown(
                        slug="meeting-summarizer",
                        description="Conflict.",
                        instructions="Conflict.",
                        display_name="Conflict",
                    ),
                    0,
                ),
            ],
        )

    async def fake_extract(url: str, paths: list[str], **kwargs):
        assert kwargs["expected_archive_sha256"] == "archive-hash"
        return ExtractedSkillCollection(
            archive_sha256="archive-hash",
            packages=[
                ExtractedSkillCandidate(
                    path="group/alpha",
                    package=ImportedSkillPackage(
                        metadata=alpha_metadata,
                        resources=[],
                        package_hash="alpha-hash",
                    ),
                ),
                ExtractedSkillCandidate(
                    path="group/broken",
                    package=None,
                    error="frontmatter 无效",
                ),
            ],
        )

    monkeypatch.setattr(skills_api, "preview_skill_source", fake_preview)
    monkeypatch.setattr(skills_api, "extract_skill_source", fake_extract)

    preview = await skills_api.preview_skill_import(
        skills_api.SkillImportPreviewRequest(url="https://example.com/archive.zip"),
        identity,
    )
    assert [item.valid for item in preview.items] == [True, False]
    assert preview.items[1].error == "技能标识与平台内置技能冲突"

    result = await skills_api.import_skill_batch(
        skills_api.SkillImportBatchRequest(
            url="https://example.com/archive.zip",
            paths=["group/alpha", "group/broken"],
            archive_sha256="archive-hash",
        ),
        identity,
    )
    assert result.imported == 1
    assert result.failed == 1
    assert [item.status for item in result.items] == ["imported", "failed"]
    assert result.items[0].skill is not None
    assert result.items[0].skill.enabled is False
    await engine.dispose()


@pytest.mark.asyncio
async def test_chat_history_replays_expanded_skill_request(
    tmp_path,
    monkeypatch,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/history.db")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    monkeypatch.setattr(chat_api, "async_session", session_factory)
    async with session_factory() as session:
        session.add(
            ChatSession(
                id="s1",
                tenant_id="t1",
                owner_user_id="u1",
                title="技能测试",
            )
        )
        session.add(
            ChatMessageRecord(
                id="m1",
                tenant_id="t1",
                session_id="s1",
                role="user",
                content="/skill:contract-review 检查付款条款",
                model_content="<skill name=\"contract-review\">rules</skill>\n\n检查付款条款",
            )
        )
        session.add(
            ChatMessageRecord(
                id="m2",
                tenant_id="t1",
                session_id="s1",
                role="assistant",
                content="已检查。",
            )
        )
        await session.commit()

    history = await chat_api._load_session_history("s1")
    assert history[0]["content"].startswith('<skill name="contract-review">')
    assert history[1] == {"role": "assistant", "content": "已检查。"}
    await engine.dispose()
