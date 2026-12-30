"""Agent Skills package loader for filesystem-backed skills."""

import mimetypes
import os
from dataclasses import dataclass
from typing import Any

from app.agent.skills.standard import package_hash, parse_skill_markdown, render_skill_markdown

MAX_RESOURCE_BYTES = 10 * 1024 * 1024
MAX_PACKAGE_BYTES = 20 * 1024 * 1024
_IGNORED_DIRECTORIES = {".git", ".svn", "node_modules", "__pycache__"}


@dataclass
class SkillResource:
    """A supporting file inside a skill package."""

    path: str
    size: int
    executable: bool = False
    content_type: str = "application/octet-stream"
    content: bytes | None = None


@dataclass
class Skill:
    """A loaded skill with its model-facing and package metadata."""

    name: str
    description: str
    instructions: str
    base_path: str
    display_name: str = ""
    resources: list[SkillResource] | None = None
    manifest: dict[str, Any] | None = None
    disable_model_invocation: bool = False
    source: str = "file"
    package_id: str | None = None
    package_hash: str = ""

    def __post_init__(self) -> None:
        if not self.display_name:
            self.display_name = self.name
        if self.resources is None:
            self.resources = []
        if self.manifest is None:
            self.manifest = {}

    def render_markdown(self) -> str:
        return render_skill_markdown(
            slug=self.name,
            description=self.description,
            instructions=self.instructions,
            manifest=self.manifest,
            disable_model_invocation=self.disable_model_invocation,
        )


def _resource_content_type(path: str, content: bytes) -> str:
    guessed, _ = mimetypes.guess_type(path)
    if guessed:
        return guessed
    if content.startswith(b"#!"):
        return "text/x-shellscript"
    return "application/octet-stream"


def _load_resources(base_path: str) -> list[SkillResource]:
    resources: list[SkillResource] = []
    total = 0
    for root, directories, files in os.walk(base_path, followlinks=False):
        directories[:] = [
            name
            for name in directories
            if name not in _IGNORED_DIRECTORIES and not name.startswith(".")
        ]
        for filename in sorted(files):
            if filename.startswith("."):
                continue
            absolute = os.path.join(root, filename)
            relative = os.path.relpath(absolute, base_path).replace(os.sep, "/")
            if relative == "SKILL.md" or os.path.islink(absolute):
                continue
            size = os.path.getsize(absolute)
            if size > MAX_RESOURCE_BYTES:
                raise ValueError(f"技能资源超过单文件上限: {relative}")
            total += size
            if total > MAX_PACKAGE_BYTES:
                raise ValueError("技能资源包超过总大小上限")
            with open(absolute, "rb") as resource_file:
                content = resource_file.read()
            resources.append(
                SkillResource(
                    path=relative,
                    size=len(content),
                    executable=bool(os.stat(absolute).st_mode & 0o111),
                    content_type=_resource_content_type(relative, content),
                    content=content,
                )
            )
    return resources


def load_skill_file(path: str, *, include_resources: bool = True) -> Skill:
    """Load a standard `SKILL.md` and optional sibling resources."""
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()
    base_path = os.path.dirname(os.path.abspath(path))
    parsed = parse_skill_markdown(content)
    resources = _load_resources(base_path) if include_resources else []
    rendered = render_skill_markdown(
        slug=parsed.slug,
        description=parsed.description,
        instructions=parsed.instructions,
        manifest=parsed.manifest,
        disable_model_invocation=parsed.disable_model_invocation,
    )

    return Skill(
        name=parsed.slug,
        description=parsed.description,
        instructions=parsed.instructions,
        base_path=base_path,
        display_name=parsed.display_name,
        resources=resources,
        manifest=parsed.manifest,
        disable_model_invocation=parsed.disable_model_invocation,
        source="file",
        package_hash=package_hash(
            rendered,
            [(resource.path, resource.content or b"") for resource in resources],
        ),
    )
