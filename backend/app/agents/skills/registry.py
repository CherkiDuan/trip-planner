from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from ...utils.logger import logger
from ...utils.path_tool import get_backend_root
from .loader import SkillLoadError, SkillLoader
from .models import SkillMetadata


class SkillRegistry:
    """缓存 backend/skills 目录下所有可用 skill 的元数据。"""

    def __init__(self, skills_root: Path | None = None, loader: SkillLoader | None = None):
        self.skills_root = skills_root or (get_backend_root() / "skills")
        self.loader = loader or SkillLoader()
        self._skills_by_id: dict[str, SkillMetadata] | None = None

    def list_skills(self) -> list[SkillMetadata]:
        # API/selector 都通过这里拿 skill 列表，内部会懒加载并缓存。
        return list(self._load_skills().values())

    def get_skill(self, skill_id: str) -> SkillMetadata | None:
        return self._load_skills().get(skill_id)

    def _load_skills(self) -> dict[str, SkillMetadata]:
        # 每个 skill 目录只识别一个 SKILL.md；坏文件会跳过，避免拖垮主链路。
        if self._skills_by_id is not None:
            return self._skills_by_id

        skills: dict[str, SkillMetadata] = {}
        if not self.skills_root.exists():
            self._skills_by_id = skills
            return skills

        for skill_file in sorted(self.skills_root.glob("*/SKILL.md")):
            try:
                metadata = self.loader.load_metadata(skill_file)
            except SkillLoadError as exc:
                logger.warning("[skills] 跳过损坏 skill {}: {}", skill_file, exc)
                continue
            skills[metadata.skill_id] = metadata

        self._skills_by_id = skills
        return skills


@lru_cache(maxsize=1)
def get_skill_registry() -> SkillRegistry:
    # 进程内单例，避免每次规划都重新扫描 skills 目录。
    return SkillRegistry()
