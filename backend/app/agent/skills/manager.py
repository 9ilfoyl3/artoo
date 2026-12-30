"""Skill discovery and progressive-disclosure loading."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass

from app.agent.skills.loader import Skill, load_skill_file

logger = logging.getLogger(__name__)

SKILL_FILENAME = "SKILL.md"
_IGNORED_DIRECTORIES = {".git", ".svn", "node_modules", "__pycache__"}


@dataclass
class SkillMetadata:
    name: str
    description: str
    base_path: str
    display_name: str
    source: str = "file"
    disable_model_invocation: bool = False
    resource_count: int = 0


class SkillManager:
    """Discover built-in and injected skills, then resolve them by canonical name."""

    def __init__(
        self,
        skill_dirs: list[str],
        allowed_skills: list[str] | None = None,
        extra_skills: list[Skill] | None = None,
    ):
        self.skill_dirs = skill_dirs
        self.allowed_skills = allowed_skills
        self._extra_skills = extra_skills or []
        self._discovered = False
        self._skills: dict[str, Skill] = {}
        self.diagnostics: list[dict[str, str]] = []

    def _is_allowed(self, name: str, display_name: str = "") -> bool:
        return (
            self.allowed_skills is None
            or name in self.allowed_skills
            or bool(display_name and display_name in self.allowed_skills)
        )

    def _register(self, skill: Skill, *, path: str | None = None) -> bool:
        existing = self._skills.get(skill.name)
        if existing is not None:
            self.diagnostics.append(
                {
                    "type": "collision",
                    "name": skill.name,
                    "winner": existing.base_path,
                    "ignored": path or skill.base_path,
                }
            )
            logger.warning(
                "忽略同名技能 %s：%s 保留，%s 被忽略",
                skill.name,
                existing.base_path,
                path or skill.base_path,
            )
            return False
        self._skills[skill.name] = skill
        return True

    def _load_file_skills(self) -> None:
        for skill_dir in self.skill_dirs:
            if not os.path.isdir(skill_dir):
                logger.warning("技能目录不存在: %s", skill_dir)
                continue
            for root, directories, files in os.walk(skill_dir, followlinks=False):
                directories[:] = [
                    name
                    for name in directories
                    if name not in _IGNORED_DIRECTORIES and not name.startswith(".")
                ]
                if SKILL_FILENAME not in files:
                    continue
                skill_file = os.path.join(root, SKILL_FILENAME)
                try:
                    skill = load_skill_file(skill_file)
                except Exception as exc:  # noqa: BLE001 - invalid skills are reported as diagnostics
                    self.diagnostics.append(
                        {
                            "type": "invalid",
                            "path": skill_file,
                            "message": str(exc),
                        }
                    )
                    logger.warning("解析技能文件失败 %s: %s", skill_file, exc)
                    directories[:] = []
                    continue
                self._register(skill, path=skill_file)
                directories[:] = []

    def _ensure_discovered(self) -> None:
        if self._discovered:
            return
        self._load_file_skills()
        for skill in self._extra_skills:
            if not self._is_allowed(skill.name, skill.display_name):
                continue
            self._register(skill)
        self._discovered = True

    def get_all_metadata(self, *, include_manual_only: bool = False) -> list[SkillMetadata]:
        """Return model-visible Level 1 metadata from the effective catalog."""
        self._ensure_discovered()
        metadata: list[SkillMetadata] = []
        for skill in self._skills.values():
            if not self._is_allowed(skill.name, skill.display_name):
                continue
            if skill.disable_model_invocation and not include_manual_only:
                continue
            metadata.append(
                SkillMetadata(
                    name=skill.name,
                    description=skill.description,
                    base_path=skill.base_path,
                    display_name=skill.display_name,
                    source=skill.source,
                    disable_model_invocation=skill.disable_model_invocation,
                    resource_count=len(skill.resources or []),
                )
            )
        return metadata

    def load_skill(self, name: str) -> Skill:
        """Load Level 2 instructions and metadata for a canonical skill name."""
        self._ensure_discovered()
        skill = self._skills.get(name)
        if skill is None or not self._is_allowed(name, skill.display_name):
            raise ValueError(f"技能未找到: {name}")
        return skill
