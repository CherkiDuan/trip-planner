"""
根据模式、偏好、交通等选择合适的旅行策略 skill。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from ...models.schemas import TripRequest
from .models import SkillMetadata, SkillTriggerSet


@dataclass(frozen=True)
class SelectionContext:
    """把 TripRequest 压缩成 selector 需要比较的字段。"""

    mode: str
    transportation: str
    preferences: frozenset[str]
    keyword_haystack: str


@dataclass(frozen=True)
class ScoredSkill:
    """带打分结果的 skill。

    selector 排序时使用 primary_score、secondary_score 和 priority 决定最终注入顺序。
    """

    metadata: SkillMetadata
    primary_score: int
    secondary_score: int


@dataclass(frozen=True)
class SkillSelectionDiagnostics:
    """selector 的观测摘要，用于日志说明选中了谁、谁被拦截。"""

    candidate_count: int
    enabled_count: int
    disabled_count: int
    fallback_candidate_count: int
    blocked_by_primary_gate: int
    selected: tuple[ScoredSkill, ...]
    fallback_used: bool


class SkillSelector:
    """根据 planning mode、交通、偏好和关键词，从 skill 元数据中选出少量可注入 skill。"""

    def __init__(self, top_n: int = 2):
        """初始化 selector，并限制最多注入的 skill 数量。"""
        self.top_n = max(1, min(top_n, 2))

    def select(
        self,
        request: TripRequest,
        mode: str,
        skills: Sequence[SkillMetadata],
    ) -> list[SkillMetadata]:
        """选择本次请求应该注入的 skill 元数据列表。

        这是兼容旧调用方的简化入口，只返回选中的 skill，不返回日志诊断信息。
        """
        # 兼容旧调用方：只返回最终 skill，不暴露诊断细节。
        diagnostics = self.select_with_diagnostics(request, mode, skills)
        return [item.metadata for item in diagnostics.selected]

    def select_with_diagnostics(
        self,
        request: TripRequest,
        mode: str,
        skills: Sequence[SkillMetadata],
    ) -> SkillSelectionDiagnostics:
        """选择 skill 并返回完整诊断信息。

        该函数是 selector 的核心流程：先过滤 disabled/fallback，再用 primary gate 判断相关性，
        最后按 primary_score、secondary_score、priority 排序挑选少量 skill。
        """
        # 选择流程分两层：primary gate 先拦截不相关 skill，再按 primary/secondary/priority 排序。
        context = self._build_context(request, mode)
        fallback_skills: list[SkillMetadata] = []
        scored: list[ScoredSkill] = []
        disabled_count = 0
        blocked_by_primary_gate = 0

        for skill in skills:
            if not skill.enabled:
                disabled_count += 1
                continue
            if skill.fallback:
                fallback_skills.append(skill)
                continue
            if not self._passes_primary_gate(skill.primary_triggers, context):
                blocked_by_primary_gate += 1
                continue
            scored.append(
                ScoredSkill(
                    metadata=skill,
                    primary_score=self._primary_score(skill.primary_triggers, context),
                    secondary_score=self._secondary_score(
                        skill.secondary_triggers,
                        context,
                        request.travel_days,
                    ),
                )
            )

        if scored:
            ranked = sorted(
                scored,
                key=lambda item: (
                    -item.primary_score,
                    -item.secondary_score,
                    -item.metadata.priority,
                    item.metadata.skill_id,
                ),
            )
            selected = tuple(ranked[: self.top_n])
            return SkillSelectionDiagnostics(
                candidate_count=len(skills),
                enabled_count=len(skills) - disabled_count,
                disabled_count=disabled_count,
                fallback_candidate_count=len(fallback_skills),
                blocked_by_primary_gate=blocked_by_primary_gate,
                selected=selected,
                fallback_used=False,
            )

        fallback = self._choose_fallback(fallback_skills)
        selected = (
            (ScoredSkill(metadata=fallback, primary_score=0, secondary_score=0),)
            if fallback
            else ()
        )
        return SkillSelectionDiagnostics(
            candidate_count=len(skills),
            enabled_count=len(skills) - disabled_count,
            disabled_count=disabled_count,
            fallback_candidate_count=len(fallback_skills),
            blocked_by_primary_gate=blocked_by_primary_gate,
            selected=selected,
            fallback_used=bool(fallback),
        )

    def _build_context(self, request: TripRequest, mode: str) -> SelectionContext:
        """把 TripRequest 转换成 selector 便于匹配的轻量上下文。"""
        # 关键词池会合并自由输入、偏好和城市，便于匹配 skill 的 keywords_any。
        preferences = frozenset(
            self._normalize(item)
            for item in request.preferences
            if isinstance(item, str) and item.strip()
        )
        keyword_haystack = self._normalize(
            " ".join(
                filter(
                    None,
                    [
                        request.free_text_input or "",
                        " ".join(request.preferences),
                        request.city,
                    ],
                )
            )
        )
        return SelectionContext(
            mode=self._normalize(mode),
            transportation=self._normalize(request.transportation),
            preferences=preferences,
            keyword_haystack=keyword_haystack,
        )

    def _passes_primary_gate(self, triggers: SkillTriggerSet, context: SelectionContext) -> bool:
        """判断 skill 是否通过第一道强相关门控。"""
        # 没有 primary 信号的普通 skill 不会自动进入，避免所有 skill 都被泛化注入。
        if not triggers.has_primary_signal():
            return False

        return any(
            (
                self._matches_mode(triggers.planning_modes, context.mode),
                self._matches_exact_any(triggers.transportation_any, context.transportation),
                self._matches_preferences_any(triggers.preferences_any, context.preferences),
                self._matches_keywords_any(triggers.keywords_any, context.keyword_haystack),
            )
        )

    def _primary_score(
        self,
        triggers: SkillTriggerSet,
        context: SelectionContext,
    ) -> int:
        """计算 skill 与本次请求的强相关分。"""
        # primary_score 衡量“这条 skill 和本次请求是否强相关”。
        score = 0
        if self._matches_mode(triggers.planning_modes, context.mode):
            score += 6

        score += self._bounded_field_score(
            self._count_preference_matches(triggers.preferences_any, context.preferences),
            first_hit_score=3,
            max_score=5,
        )
        score += self._bounded_field_score(
            self._count_keyword_matches(triggers.keywords_any, context.keyword_haystack),
            first_hit_score=2,
            max_score=4,
        )
        score += self._bounded_field_score(
            self._count_exact_matches(triggers.transportation_any, context.transportation),
            first_hit_score=1,
            max_score=1,
        )
        return score

    def _secondary_score(
        self,
        triggers: SkillTriggerSet,
        context: SelectionContext,
        travel_days: int,
    ) -> int:
        """计算 skill 的弱相关排序增强分。"""
        # secondary_score 只做排序增强，例如天数范围、偏好等弱匹配。
        score = 0
        score += self._bounded_field_score(
            self._count_exact_matches(triggers.transportation_any, context.transportation),
            first_hit_score=1,
            max_score=1,
        )
        score += self._bounded_field_score(
            self._count_preference_matches(triggers.preferences_any, context.preferences),
            first_hit_score=1,
            max_score=2,
        )
        score += self._bounded_field_score(
            self._count_keyword_matches(triggers.keywords_any, context.keyword_haystack),
            first_hit_score=1,
            max_score=2,
        )
        if self._matches_day_range(triggers, travel_days):
            score += 1
        return score

    def _choose_fallback(self, fallback_skills: Sequence[SkillMetadata]) -> SkillMetadata | None:
        """在没有普通 skill 命中时选择一个 fallback skill。"""
        # 没有任何普通 skill 命中时，选择优先级最高的 fallback skill 兜底。
        if not fallback_skills:
            return None
        return sorted(
            fallback_skills,
            key=lambda item: (-item.priority, item.skill_id),
        )[0]

    def _matches_mode(self, modes: Sequence[str], mode: str) -> bool:
        """判断 planning_mode 是否命中触发器。"""
        if not mode:
            return False
        return mode in {self._normalize(item) for item in modes}

    def _matches_exact_any(self, values: Sequence[str], current_value: str) -> bool:
        """判断当前字段是否精确命中候选值之一。"""
        if not current_value:
            return False
        return current_value in {self._normalize(item) for item in values}

    def _matches_preferences_any(
        self,
        values: Sequence[str],
        preferences: frozenset[str],
    ) -> bool:
        """判断用户偏好中是否命中触发器关键词。"""
        return self._count_preference_matches(values, preferences) > 0

    def _matches_keywords_any(self, values: Sequence[str], haystack: str) -> bool:
        """判断自由文本/偏好/城市合并文本中是否包含触发关键词。"""
        return self._count_keyword_matches(values, haystack) > 0

    def _count_exact_matches(self, values: Sequence[str], current_value: str) -> int:
        """统计精确匹配数量。"""
        if not current_value:
            return 0
        return sum(1 for item in values if self._normalize(item) == current_value)

    def _count_preference_matches(
        self,
        values: Sequence[str],
        preferences: frozenset[str],
    ) -> int:
        """统计偏好标签命中的数量。"""
        normalized_values = {self._normalize(item) for item in values if self._normalize(item)}
        return sum(1 for item in normalized_values if item in preferences)

    def _count_keyword_matches(self, values: Sequence[str], haystack: str) -> int:
        """统计关键词在合并文本中出现的命中数量。"""
        if not haystack:
            return 0
        normalized_values = {self._normalize(item) for item in values if self._normalize(item)}
        return sum(1 for item in normalized_values if item in haystack)

    def _matches_day_range(self, triggers: SkillTriggerSet, travel_days: int) -> bool:
        """判断旅行天数是否落在 skill 的二级触发范围内。"""
        min_days = triggers.min_days
        max_days = triggers.max_days
        if min_days is None and max_days is None:
            return False
        if min_days is not None and travel_days < min_days:
            return False
        if max_days is not None and travel_days > max_days:
            return False
        return True

    def _bounded_field_score(self, match_count: int, first_hit_score: int, max_score: int) -> int:
        """把命中数量转换成有上限的字段得分。"""
        if match_count <= 0:
            return 0
        return min(max_score, first_hit_score + (match_count - 1))

    def _normalize(self, text: str) -> str:
        """归一化 selector 比较用文本。"""
        return (text or "").strip().lower()
