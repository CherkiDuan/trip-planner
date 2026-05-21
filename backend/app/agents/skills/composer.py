"""
把选中的 skill 拼接成 prompt guidance。
"""

from __future__ import annotations

from typing import Sequence

from .loader import SkillLoader
from .models import SkillMetadata


class SkillComposer:
    """把选中的 skill 正文拼成可注入 prompt 的 Skills section。"""

    def __init__(self, loader: SkillLoader | None = None, char_limit: int = 1200):
        self.loader = loader or SkillLoader()
        self.char_limit = char_limit

    def compose(self, skills: Sequence[SkillMetadata]) -> str:
        # 为了控制 prompt 长度，多个 skill 合并后会按 char_limit 截断。
        if not skills or self.char_limit <= 0:
            return ""

        sections: list[str] = []
        for metadata in skills:
            loaded_skill = self.loader.load_skill(metadata.path)
            sections.append(f"### {loaded_skill.metadata.name}\n{loaded_skill.body}")

        combined = "\n\n".join(section.strip() for section in sections if section.strip())
        if len(combined) <= self.char_limit:
            return combined

        if self.char_limit <= 3:
            return combined[: self.char_limit]

        return combined[: self.char_limit - 3].rstrip() + "..."
