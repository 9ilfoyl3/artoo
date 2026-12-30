"""Agent Skills compatible manifest parsing and serialization."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

import yaml

MAX_SKILL_NAME_LENGTH = 64
MAX_SKILL_DESCRIPTION_LENGTH = 1024
_SKILL_NAME_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class SkillFormatError(ValueError):
    """The skill package does not satisfy the supported Agent Skills contract."""


@dataclass
class ParsedSkillMarkdown:
    slug: str
    description: str
    instructions: str
    display_name: str
    manifest: dict[str, Any] = field(default_factory=dict)
    disable_model_invocation: bool = False


def validate_skill_slug(slug: str) -> str:
    value = (slug or "").strip()
    if not value:
        raise SkillFormatError("技能标识不能为空")
    if len(value) > MAX_SKILL_NAME_LENGTH:
        raise SkillFormatError(f"技能标识不能超过 {MAX_SKILL_NAME_LENGTH} 个字符")
    if not _SKILL_NAME_PATTERN.fullmatch(value):
        raise SkillFormatError(
            "技能标识只能包含小写字母、数字和不连续连字符，且不能以连字符开头或结尾"
        )
    return value


def validate_skill_description(description: str) -> str:
    value = (description or "").strip()
    if not value:
        raise SkillFormatError("技能描述不能为空")
    if len(value) > MAX_SKILL_DESCRIPTION_LENGTH:
        raise SkillFormatError(
            f"技能描述不能超过 {MAX_SKILL_DESCRIPTION_LENGTH} 个字符"
        )
    return value


def _split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    if not lines or lines[0].strip() != "---":
        raise SkillFormatError("SKILL.md 必须以 YAML frontmatter 开头")
    closing_index = next(
        (index for index, line in enumerate(lines[1:], start=1) if line.strip() == "---"),
        None,
    )
    if closing_index is None:
        raise SkillFormatError("SKILL.md 的 frontmatter 缺少结束分隔符 ---")
    raw_frontmatter = "\n".join(lines[1:closing_index])
    body = "\n".join(lines[closing_index + 1 :]).strip()
    try:
        frontmatter = yaml.safe_load(raw_frontmatter)
    except yaml.YAMLError as exc:
        raise SkillFormatError(f"SKILL.md frontmatter 不是有效的 YAML：{exc}") from exc
    if not isinstance(frontmatter, dict):
        raise SkillFormatError("SKILL.md frontmatter 必须是 YAML 映射")
    return frontmatter, body


def _display_name_from_manifest(slug: str, manifest: dict[str, Any]) -> str:
    metadata = manifest.get("metadata")
    if isinstance(metadata, dict):
        value = metadata.get("display-name") or metadata.get("display_name")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return slug


def parse_skill_markdown(content: str | bytes) -> ParsedSkillMarkdown:
    if isinstance(content, bytes):
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise SkillFormatError("SKILL.md 必须使用 UTF-8 编码") from exc
    else:
        text = content

    frontmatter, body = _split_frontmatter(text)
    raw_slug = frontmatter.get("name")
    if not isinstance(raw_slug, str):
        raise SkillFormatError("SKILL.md frontmatter 缺少字符串类型的 name")
    slug = validate_skill_slug(raw_slug)
    description = validate_skill_description(
        frontmatter.get("description")
        if isinstance(frontmatter.get("description"), str)
        else ""
    )
    if not body:
        raise SkillFormatError("SKILL.md 正文不能为空")

    disable_value = frontmatter.get("disable-model-invocation", False)
    if not isinstance(disable_value, bool):
        raise SkillFormatError("disable-model-invocation 必须是布尔值")

    manifest = {
        key: value
        for key, value in frontmatter.items()
        if key not in {"name", "description", "disable-model-invocation"}
    }
    return ParsedSkillMarkdown(
        slug=slug,
        description=description,
        instructions=body,
        display_name=_display_name_from_manifest(slug, manifest),
        manifest=manifest,
        disable_model_invocation=disable_value,
    )


def render_skill_markdown(
    *,
    slug: str,
    description: str,
    instructions: str,
    manifest: dict[str, Any] | None = None,
    disable_model_invocation: bool = False,
) -> str:
    frontmatter: dict[str, Any] = {
        "name": validate_skill_slug(slug),
        "description": validate_skill_description(description),
    }
    for key, value in (manifest or {}).items():
        if key not in {"name", "description", "disable-model-invocation"}:
            frontmatter[key] = value
    frontmatter["disable-model-invocation"] = bool(disable_model_invocation)
    serialized = yaml.safe_dump(
        frontmatter,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    ).strip()
    return f"---\n{serialized}\n---\n\n{instructions.strip()}\n"


def package_hash(skill_markdown: str, resources: list[tuple[str, bytes]]) -> str:
    digest = hashlib.sha256()
    digest.update(b"SKILL.md\0")
    digest.update(skill_markdown.encode("utf-8"))
    digest.update(b"\0")
    for path, content in sorted(resources, key=lambda item: item[0]):
        digest.update(path.encode("utf-8"))
        digest.update(b"\0")
        digest.update(content)
        digest.update(b"\0")
    return digest.hexdigest()
