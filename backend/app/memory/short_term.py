"""轻量短期旅行记忆。
进程内短期记忆，保存进程内最近规划快照。
规划成功后，把本次规划的结果TripPlan相关字段保存到ShortTermMemoryService类的_snapshots属性中。
然后下一次规划，如果城市相同，就取出这个快照，用字符串拼接一个摘要，作为短期记忆注入上下文。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Optional

from ..models.schemas import TripPlan, TripRequest


DEFAULT_SHORT_TERM_KEY = "default"


@dataclass(frozen=True)
class ShortTermMemorySnapshot:
    """当前进程内最近一次成功规划的轻量快照。

    它只保存“同条件规划”最有用的少量字段，不保存完整 TripPlan。
    """

    city: str
    planning_mode: str
    memory_mode: str
    transportation: str
    accommodation: str
    preferences: tuple[str, ...]
    free_text_input: str
    attraction_names: tuple[str, ...]

    def matches(self, request: TripRequest, planning_mode: str) -> bool:
        """判断这份短期快照是否适合注入当前请求。"""
        # 短期记忆只在“同城市、同模式、同交通住宿”等条件匹配时注入，避免误导新请求。
        return (
            self.city == request.city
            and self.planning_mode == planning_mode
            and self.memory_mode == request.memory_mode
            and self.transportation == request.transportation
            and self.accommodation == request.accommodation
        )

    def summary(self) -> str:
        """把短期快照转换成可注入 prompt 的中文摘要。"""
        # 返回可直接放入 prompt 的简短摘要，而不是完整历史计划。
        lines = ["短期记忆摘要:"]
        if self.preferences:
            lines.append(f"- 最近一次同条件规划偏好: {'、'.join(self.preferences)}。")
        if self.free_text_input:
            lines.append(f"- 最近一次同条件补充要求: {self.free_text_input}。")
        if self.attraction_names:
            lines.append(f"- 最近一次同条件安排过的景点: {'、'.join(self.attraction_names)}。")
        return "\n".join(lines)


class ShortTermMemoryService:
    """进程内短期记忆服务。

    它用于同一后端进程内的“最近一次相似规划”提示，不落库，重启后自动清空。
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._snapshots: dict[str, ShortTermMemorySnapshot] = {}

    def update_successful_trip(
        self,
        request: TripRequest,
        plan: TripPlan,
        planning_mode: str,
        memory_key: str = DEFAULT_SHORT_TERM_KEY,
    ) -> None:
        """记录一次成功规划的短期快照。"""
        # 只保留最近一次成功规划的轻量快照，不写入数据库。
        attraction_names = []
        seen = set()
        for day in plan.days:
            for attraction in day.attractions:
                name = (attraction.name or "").strip()
                if name and name not in seen:
                    seen.add(name)
                    attraction_names.append(name)

        snapshot = ShortTermMemorySnapshot(
            city=request.city,
            planning_mode=planning_mode,
            memory_mode=request.memory_mode,
            transportation=request.transportation,
            accommodation=request.accommodation,
            preferences=tuple(request.preferences or ()),
            free_text_input=request.free_text_input or "",
            attraction_names=tuple(attraction_names[:8]),
        )
        with self._lock:
            self._snapshots[memory_key] = snapshot

    def build_summary(
        self,
        request: TripRequest,
        planning_mode: str,
        memory_key: str = DEFAULT_SHORT_TERM_KEY,
    ) -> str:
        """为当前请求构建短期记忆摘要；不匹配则返回空字符串。"""
        # 不匹配当前请求时返回空串，调用方会把它视为“本轮无短期记忆”。
        if not request.memory_enabled or request.memory_mode == "none":
            return ""

        with self._lock:
            snapshot: Optional[ShortTermMemorySnapshot] = self._snapshots.get(memory_key)
        if not snapshot or not snapshot.matches(request, planning_mode):
            return ""
        return snapshot.summary()

    def clear(self, memory_key: str = DEFAULT_SHORT_TERM_KEY) -> None:
        """清除指定 key 的短期记忆，主要供测试或手动重置使用。"""
        with self._lock:
            self._snapshots.pop(memory_key, None)


_short_term_memory_service = ShortTermMemoryService()


def get_short_term_memory_service() -> ShortTermMemoryService:
    """获取进程内短期记忆服务。"""
    return _short_term_memory_service
