from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SkillTriggerSet:
    """一个 skill 的触发条件集合。

    selector 会分别用 primary/secondary 两组 TriggerSet 打分，判断 skill 是否应该注入上下文。
    """

    planning_modes: tuple[str, ...] = ()
    transportation_any: tuple[str, ...] = ()
    preferences_any: tuple[str, ...] = ()
    keywords_any: tuple[str, ...] = ()
    min_days: int | None = None
    max_days: int | None = None

    def has_primary_signal(self) -> bool:
        """判断这组触发器里是否包含可作为主门控的信号。"""
        return any(
            (
                self.planning_modes,
                self.transportation_any,
                self.preferences_any,
                self.keywords_any,
            )
        )


@dataclass(frozen=True)
class SkillMetadata:
    """从 skill markdown front matter 中解析出的元数据。"""

    skill_id: str
    name: str
    description: str
    priority: int
    enabled: bool
    fallback: bool
    primary_triggers: SkillTriggerSet
    secondary_triggers: SkillTriggerSet
    path: Path


@dataclass(frozen=True)
class LoadedSkill:
    """已经加载完成的 skill。

    metadata 用于筛选和排序，body 是最终可能注入 planner 上下文的正文。
    """

    metadata: SkillMetadata
    body: str
