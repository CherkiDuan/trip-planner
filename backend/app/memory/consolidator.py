"""旅行记忆整合器。
在行程保存后更新 profile memory 和 short-term memory。"""

from __future__ import annotations

from pathlib import Path

from ..models.schemas import TripPlan, TripRequest
from .profile_memory import ProfileMemoryService
from .short_term import get_short_term_memory_service


class TravelMemoryConsolidator:
    """把成功规划结果整合进长期语义记忆和短期记忆。

    TravelMemoryService 保存历史行程后，会通过它把同一份 TripPlan 同步给画像记忆和短期记忆。
    """

    def __init__(self, db_path: str | Path | None = None):
        self.profile_memory = ProfileMemoryService(db_path=db_path)
        self.short_term_memory = get_short_term_memory_service()

    def consolidate_successful_trip(
        self,
        request: TripRequest,
        plan: TripPlan,
        planning_mode: str,
    ) -> None:
        """将一次成功规划写入所有需要更新的记忆子系统。"""
        # 一次成功规划会同时更新长期用户画像和进程内短期记忆。
        self.profile_memory.update_from_trip(
            request=request,
            plan=plan,
            planning_mode=planning_mode,
        )
        self.short_term_memory.update_successful_trip(
            request=request,
            plan=plan,
            planning_mode=planning_mode,
        )
