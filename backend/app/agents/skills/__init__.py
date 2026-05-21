"""
skills 子系统对外入口。
"""

from __future__ import annotations

from ...models.schemas import TripRequest
from ...utils.logger import logger
from .composer import SkillComposer
from .loader import SkillLoadError, SkillLoader
from .models import LoadedSkill, SkillMetadata, SkillTriggerSet
from .registry import SkillRegistry, get_skill_registry
from .selector import ScoredSkill, SkillSelectionDiagnostics, SkillSelector

"""
skill 调用链路：registry 知道有哪几个skill——>
               loader 从 SKILL.md 读取 skill metadata 和正文——>
               selector 根据模式、偏好、交通等选择合适的旅行策略 skill——>
               composer 把选中的 skill 拼接成 prompt guidance.
"""

def build_skill_guidance(
    request: TripRequest,
    mode: str,
    registry: SkillRegistry | None = None,
    selector: SkillSelector | None = None,
    composer: SkillComposer | None = None,
) -> str:
    """根据本次旅行请求选择 skills，并组合成可注入 planner 上下文的文本。"""
    # 这是 skills 子系统对 planner 暴露的主入口：加载 registry -> selector 打分 -> composer 拼接。
    registry = registry or get_skill_registry()
    selector = selector or SkillSelector(top_n=2)
    composer = composer or SkillComposer()

    try:
        skills = registry.list_skills()
        if hasattr(selector, "select_with_diagnostics"):
            diagnostics = selector.select_with_diagnostics(request, mode, skills)
            selected = [item.metadata for item in diagnostics.selected]
        else:
            selected = selector.select(request, mode, skills)
            diagnostics = None
        guidance = composer.compose(selected)
        _log_skill_selection(diagnostics, skills, guidance)
        return guidance
    except Exception as exc:
        logger.warning(
            "[skills] event=guidance_failed selected=- blocked=- injected=False error_type={} error={}",
            type(exc).__name__,
            str(exc).replace("\n", " ")[:300],
        )
        return ""


def _log_skill_selection(
    diagnostics: SkillSelectionDiagnostics | None,
    skills: list[SkillMetadata],
    guidance: str,
) -> None:
    """记录 skill selector 的摘要诊断信息，不打印 skill 正文。"""
    injected = bool(guidance.strip())
    if diagnostics is None:
        logger.info(
            "[skills] event=selection candidates={} enabled=- selected={} blocked=- "
            "fallback_used=- injected={}",
            len(skills),
            "-",
            injected,
        )
        return

    logger.info(
        "[skills] event=selection candidates={} enabled={} selected={} blocked={} "
        "fallback_used={} injected={}",
        diagnostics.candidate_count,
        diagnostics.enabled_count,
        _format_selected_skills(diagnostics.selected),
        diagnostics.blocked_by_primary_gate,
        diagnostics.fallback_used,
        injected,
    )


def _format_selected_skills(selected: tuple[ScoredSkill, ...]) -> str:
    """把已选 skill 压缩成稳定日志字段。"""
    if not selected:
        return "-"
    return "|".join(
        (
            f"{item.metadata.skill_id}"
            f"(primary={item.primary_score},secondary={item.secondary_score},fallback={item.metadata.fallback})"
        )
        for item in selected
    )


__all__ = [
    "LoadedSkill",
    "ScoredSkill",
    "SkillComposer",
    "SkillLoadError",
    "SkillLoader",
    "SkillMetadata",
    "SkillRegistry",
    "SkillSelectionDiagnostics",
    "SkillSelector",
    "SkillTriggerSet",
    "build_skill_guidance",
    "get_skill_registry",
]
