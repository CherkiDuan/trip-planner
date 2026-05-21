"""
本地旅行历史与长期记忆服务。
Memory 主服务，负责保存历史行程、抽取访问景点、构造记忆上下文。
构造上下文记忆时，会调用编写的函数，把短期记忆写成字符串，从数据库表中查询该用户在该城市去过的景点并写成字符串，再调用函数把用户画像记忆写成字符串，
然后把三份字符串拼接起来，并根据故地重游或规避重复景点模式再拼几句字符串，一起放入context的记忆section里。
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from functools import lru_cache
from typing import Any

from ..config import get_settings
from ..models.schemas import TripPlan, TripRequest
from ..utils.logger import logger
from ..utils.path_tool import get_abs_path
from .consolidator import TravelMemoryConsolidator
from .profile_memory import EMPTY_PROFILE_SUMMARY, ProfileMemoryService
from .short_term import get_short_term_memory_service


class TravelMemoryError(RuntimeError):
    """旅行记忆异常。

    主要用于把历史记录不存在、记忆数据异常等可预期问题传递给 API 层。
    """


class TravelMemoryService:
    """SQLite 本地单用户旅行记忆服务。

    它负责保存完整历史行程、抽取访问过的景点，并为 planner 构造可注入的 memory context。
    这份memory context摘要不像RAG那样用chain生成，而是我们自己用字符串写一段摘要。
    """

    def __init__(self):
        """初始化本地 SQLite 记忆服务。"""
        self.settings = get_settings()
        self.db_path = get_abs_path(self.settings.travel_memory_db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self):
        """创建一个带 Row 工厂的 SQLite 连接。"""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        """初始化旅行历史表和已访问景点索引表。"""
        # trip_history 保存完整请求/结果；visited_attractions 是为 avoid/revisit 快速查询准备的索引表。
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS trip_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    city TEXT NOT NULL,
                    start_date TEXT NOT NULL,
                    end_date TEXT NOT NULL,
                    request_json TEXT NOT NULL,
                    plan_json TEXT NOT NULL,
                    planning_mode TEXT,
                    knowledge_vector_store TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS visited_attractions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trip_id INTEGER NOT NULL,
                    city TEXT NOT NULL,
                    name TEXT NOT NULL,
                    poi_id TEXT,
                    address TEXT,
                    visit_date TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(trip_id) REFERENCES trip_history(id) ON DELETE CASCADE
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_trip_history_city ON trip_history(city)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_visited_city_name ON visited_attractions(city, name)")

    def save_trip(
        self,
        request: TripRequest,
        plan: TripPlan,
        planning_mode: str | None = None,
    ) -> int | None:
        """保存一次成功旅行规划。

        它会写入完整 TripRequest/TripPlan，抽取每天景点到 visited_attractions，
        并触发长期用户画像和短期记忆整合。
        """
        # 保存历史后再做记忆整合；整合失败不会回滚历史记录。
        if not self.settings.travel_memory_enabled:
            return None

        created_at = datetime.now().isoformat(timespec="seconds")
        request_data = request.model_dump()
        plan_data = plan.model_dump()
        planning_mode = planning_mode or request.planning_mode or "default"

        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO trip_history (
                    city, start_date, end_date, request_json, plan_json,
                    planning_mode, knowledge_vector_store, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    plan.city,
                    plan.start_date,
                    plan.end_date,
                    json.dumps(request_data, ensure_ascii=False),
                    json.dumps(plan_data, ensure_ascii=False),
                    planning_mode,
                    request.knowledge_vector_store,
                    created_at,
                ),
            )
            trip_id = int(cursor.lastrowid)

            for item in self._extract_attractions(plan):
                conn.execute(
                    """
                    INSERT INTO visited_attractions (
                        trip_id, city, name, poi_id, address, visit_date, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        trip_id,
                        plan.city,
                        item["name"],
                        item.get("poi_id"),
                        item.get("address"),
                        item.get("visit_date"),
                        created_at,
                    ),
                )

        logger.info("[travel-memory]历史行程已保存: id={}, city={}", trip_id, plan.city)
        try:
            TravelMemoryConsolidator(db_path=self.db_path).consolidate_successful_trip(
                request=request,
                plan=plan,
                planning_mode=planning_mode,
            )
        except Exception as exc:
            logger.warning("[travel-memory]用户画像整合失败,不影响历史行程保存: {}", exc)
        return trip_id

    def _extract_attractions(self, plan: TripPlan) -> list[dict[str, Any]]:
        """从 TripPlan 中抽取去重后的景点记录。"""
        # 从每天行程里抽取去重后的景点，用于后续避免重复或故地重游。
        items: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for day in plan.days:
            for attraction in day.attractions:
                name = (attraction.name or "").strip()
                if not name:
                    continue
                key = (plan.city, name)
                if key in seen:
                    continue
                seen.add(key)
                items.append(
                    {
                        "name": name,
                        "poi_id": attraction.poi_id or "",
                        "address": attraction.address or "",
                        "visit_date": day.date,
                    }
                )
        return items

    def list_history(self, limit: int = 30) -> list[dict[str, Any]]:
        """返回最近的历史行程摘要列表。"""
        # 历史列表只返回摘要字段，详情里的 request/plan JSON 留给 get_history。
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, city, start_date, end_date, planning_mode,
                       knowledge_vector_store, created_at
                FROM trip_history
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_history(self, history_id: int) -> dict[str, Any]:
        """读取单条历史行程详情，并还原 request/plan JSON。"""
        # 详情接口会把 SQLite 中的 JSON 字符串还原为前端可直接展示的对象。
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM trip_history WHERE id = ?",
                (history_id,),
            ).fetchone()
        if not row:
            raise TravelMemoryError("历史行程不存在")
        data = dict(row)
        data["request"] = json.loads(data.pop("request_json"))
        data["plan"] = json.loads(data.pop("plan_json"))
        return data

    def delete_history(self, history_id: int) -> None:
        """删除一条历史行程及其关联的已访问景点索引。"""
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT id FROM trip_history WHERE id = ?", (history_id,)).fetchone()
            if not row:
                raise TravelMemoryError("历史行程不存在")
            conn.execute("DELETE FROM visited_attractions WHERE trip_id = ?", (history_id,))
            conn.execute("DELETE FROM trip_history WHERE id = ?", (history_id,))

    def get_city_memory(self, city: str | None = None) -> dict[str, Any]:
        """按城市聚合历史访问景点，形成长期情景记忆。"""
        # 按城市聚合曾经访问过的景点，这是长期情景记忆的来源。
        params: tuple[Any, ...]
        where_clause = ""
        if city:
            where_clause = "WHERE city = ?"
            params = (city,)
        else:
            params = ()

        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT city, name, poi_id, address,
                       COUNT(*) AS visit_count,
                       MAX(visit_date) AS last_visit_date,
                       MAX(created_at) AS last_seen_at
                FROM visited_attractions
                {where_clause}
                GROUP BY city, name, poi_id, address
                ORDER BY last_seen_at DESC, visit_count DESC
                """,
                params,
            ).fetchall()

        attractions = [dict(row) for row in rows]
        return {
            "city": city or "",
            "attractions": attractions,
            "summary": self.build_memory_summary(city or "", attractions),
        }

    def build_memory_context(
        self,
        request: TripRequest,
        planning_mode: str | None = None,
    ) -> str:
        """根据请求构造可注入 Agent 的旅行记忆上下文。

        它会根据 memory_enabled 和 memory_mode 决定是否注入短期记忆、
        城市历史景点记忆，以及跨城市的用户画像摘要。
        如果选择了故地重游或者避免重复景点，会在该函数中写上提示字符串，一并注入context。
        """
        # memory context 最终会进入 prompt；这里根据 none/avoid_repeats/revisit 控制注入内容。
        if not self.settings.travel_memory_enabled:
            self._log_memory_context(
                request=request,
                reason="settings_disabled",
                short_term=False,
                episodic=False,
                profile=False,
            )
            return ""
        if not request.memory_enabled:
            self._log_memory_context(
                request=request,
                reason="request_disabled",
                short_term=False,
                episodic=False,
                profile=False,
            )
            return ""
        if request.memory_mode == "none":
            self._log_memory_context(
                request=request,
                reason="memory_mode_none",
                short_term=False,
                episodic=False,
                profile=False,
            )
            return ""

        planning_mode = planning_mode or request.planning_mode or "default"
        lines = ["旅行记忆上下文:"]

        short_term_summary = get_short_term_memory_service().build_summary(
            request=request,
            planning_mode=planning_mode,
        )
        if short_term_summary:
            lines.append(short_term_summary)

        memory = self.get_city_memory(request.city)
        # episodic memory 表示“在这个城市过去去过哪些地点”，用于避免重复或二刷。
        attractions = memory["attractions"]
        visited_names = [item["name"] for item in attractions[:20]]
        episodic_injected = bool(visited_names)
        if visited_names:
            lines.append("长期情景记忆:")
            lines.append(f"- 用户过去在{request.city}去过: {'、'.join(visited_names)}。")

        if request.memory_mode == "avoid_repeats":
            lines.append("- 本次用户选择避免重复景点,请优先推荐未访问过的景点。")
            lines.append("- 如必须安排已去过景点,请说明是因为路线、预约或经典必游原因。")
        elif request.memory_mode == "revisit":
            revisit = [name for name in request.revisit_attractions if name]
            if revisit:
                lines.append(f"- 用户希望故地重游: {'、'.join(revisit)}。")
                lines.append("- 请围绕这些地点安排更深度、不同视角或更轻松的二刷体验。")
            else:
                lines.append("- 用户选择故地重游,可从历史景点中挑选适合深度二刷的地点。")

        profile_summary = self.get_profile_summary()
        # profile memory 是跨城市的用户画像，例如常用交通、偏好、常去城市。
        profile_injected = profile_summary != EMPTY_PROFILE_SUMMARY
        if profile_summary != EMPTY_PROFILE_SUMMARY:
            lines.append("长期语义记忆:")
            lines.append(profile_summary)

        if len(lines) == 1:
            self._log_memory_context(
                request=request,
                reason="no_data",
                short_term=bool(short_term_summary),
                episodic=episodic_injected,
                profile=profile_injected,
            )
            return ""
        self._log_memory_context(
            request=request,
            reason="injected",
            short_term=bool(short_term_summary),
            episodic=episodic_injected,
            profile=profile_injected,
        )
        return "\n".join(lines)

    def _log_memory_context(
        self,
        request: TripRequest,
        reason: str,
        short_term: bool,
        episodic: bool,
        profile: bool,
    ) -> None:
        """输出 memory context 注入状态的结构化摘要日志。"""
        logger.info(
            "[memory] event=context memory_enabled={} memory_mode={} reason={} "
            "short_term={} episodic={} profile={}",
            request.memory_enabled,
            request.memory_mode,
            reason,
            short_term,
            episodic,
            profile,
        )

    def build_memory_summary(self, city: str, attractions: list[dict[str, Any]]) -> str:
        """把历史景点列表压缩成给前端查看的摘要文本。"""
        # 给记忆查看接口使用的人类可读摘要，不直接参与 Agent 推理。
        if not attractions:
            return "暂无历史旅行记忆"
        names = [item["name"] for item in attractions[:12]]
        prefix = f"{city}历史去过景点" if city else "历史去过景点"
        return f"{prefix}: {'、'.join(names)}"

    def get_profile_summary(self) -> str:
        """获取默认用户画像摘要。

        该摘要来自 ProfileMemoryService，用于 build_memory_context 中的长期语义记忆。
        """
        if not self.settings.travel_memory_enabled:
            return EMPTY_PROFILE_SUMMARY
        return ProfileMemoryService(db_path=self.db_path).get_profile_summary()


@lru_cache(maxsize=1)
def get_travel_memory_service() -> TravelMemoryService:
    """获取本地旅行记忆服务单例。"""
    # 进程内单例，避免每个请求重复初始化 SQLite 连接和表结构。
    return TravelMemoryService()
