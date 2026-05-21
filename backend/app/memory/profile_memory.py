"""
长期语义记忆: 用户画像摘要。
根据历史规划统计偏好并生成摘要。
长期情景记忆是记录了该用户在目标城市去过的景点；
长期用户画像基于是记录了该用户常去的城市、常用交通方式、常用的旅行模式/记忆模式等用户偏好信息。
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import get_settings
from ..models.schemas import TripPlan, TripRequest
from ..utils.path_tool import get_abs_path


DEFAULT_PROFILE_KEY = "default"
EMPTY_PROFILE_SUMMARY = "暂无用户画像摘要"


class ProfileMemoryService:
    """基于 SQLite 的默认用户画像摘要服务。

    它把多次成功规划中的城市、交通、住宿、偏好等统计成长期用户画像，
    再生成一段可注入 context Memory section 的自然语言摘要。
    这份摘要不像RAG那样用chain生成，而是我们自己用字符串写一段摘要。
    """

    def __init__(self, db_path: str | Path | None = None):
        settings = get_settings()
        self.db_path = Path(db_path) if db_path else get_abs_path(settings.travel_memory_db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        """初始化用户画像表。"""
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_profile_memory (
                    profile_key TEXT PRIMARY KEY,
                    trip_count INTEGER NOT NULL DEFAULT 0,
                    city_counts_json TEXT NOT NULL DEFAULT '{}',
                    transportation_counts_json TEXT NOT NULL DEFAULT '{}',
                    accommodation_counts_json TEXT NOT NULL DEFAULT '{}',
                    preference_counts_json TEXT NOT NULL DEFAULT '{}',
                    planning_mode_counts_json TEXT NOT NULL DEFAULT '{}',
                    memory_mode_counts_json TEXT NOT NULL DEFAULT '{}',
                    summary TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                )
                """
            )

    def update_from_trip(
        self,
        request: TripRequest,
        plan: TripPlan,
        planning_mode: str | None = None,
        profile_key: str = DEFAULT_PROFILE_KEY,
    ) -> dict[str, Any]:
        """根据一次成功规划更新用户画像统计和摘要。"""
        # 每次成功规划后，把城市、交通、住宿、偏好等统计到默认用户画像里。
        profile = self.get_profile(profile_key, rebuild_from_history=False) or self._empty_profile(profile_key)

        profile["trip_count"] += 1
        self._increment(profile["city_counts"], plan.city or request.city)
        self._increment(profile["transportation_counts"], request.transportation)
        self._increment(profile["accommodation_counts"], request.accommodation)
        for preference in request.preferences or []:
            self._increment(profile["preference_counts"], preference)
        self._increment(profile["planning_mode_counts"], planning_mode or request.planning_mode or "default")
        self._increment(profile["memory_mode_counts"], request.memory_mode or "none")

        profile["summary"] = self._build_summary(profile)
        profile["updated_at"] = datetime.now().isoformat(timespec="seconds")
        self._save_profile(profile)
        return profile

    def get_profile(
        self,
        profile_key: str = DEFAULT_PROFILE_KEY,
        rebuild_from_history: bool = True,
    ) -> dict[str, Any] | None:
        """读取用户画像；必要时可从历史行程表重建。"""
        # 如果画像表还没初始化，但历史表里有数据，可以按历史记录重建一次。
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM user_profile_memory WHERE profile_key = ?",
                (profile_key,),
            ).fetchone()

        if not row and rebuild_from_history:
            rebuilt = self.rebuild_from_history(profile_key)
            return rebuilt if rebuilt["trip_count"] else None
        if not row:
            return None
        return self._decode_profile(dict(row))

    def get_profile_summary(self, profile_key: str = DEFAULT_PROFILE_KEY) -> str:
        """返回可直接注入 prompt 的用户画像摘要。"""
        profile = self.get_profile(profile_key)
        if not profile or profile["trip_count"] <= 0:
            return EMPTY_PROFILE_SUMMARY
        return profile.get("summary") or self._build_summary(profile)

    def rebuild_from_history(self, profile_key: str = DEFAULT_PROFILE_KEY) -> dict[str, Any]:
        """从 trip_history 全量重放，重新生成用户画像。"""
        # 从 trip_history 全量回放生成画像，适合首次启用画像或表数据丢失后的恢复。
        profile = self._empty_profile(profile_key)
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT city, request_json, plan_json, planning_mode
                    FROM trip_history
                    ORDER BY id ASC
                    """
                ).fetchall()
        except sqlite3.OperationalError:
            return profile

        for row in rows:
            try:
                request_data = json.loads(row["request_json"])
                plan_data = json.loads(row["plan_json"])
            except Exception:
                continue

            profile["trip_count"] += 1
            self._increment(profile["city_counts"], plan_data.get("city") or row["city"])
            self._increment(profile["transportation_counts"], request_data.get("transportation"))
            self._increment(profile["accommodation_counts"], request_data.get("accommodation"))
            for preference in request_data.get("preferences") or []:
                self._increment(profile["preference_counts"], preference)
            self._increment(profile["planning_mode_counts"], row["planning_mode"] or request_data.get("planning_mode") or "default")
            self._increment(profile["memory_mode_counts"], request_data.get("memory_mode") or "none")

        profile["summary"] = self._build_summary(profile)
        profile["updated_at"] = datetime.now().isoformat(timespec="seconds")
        if profile["trip_count"]:
            self._save_profile(profile)
        return profile

    def _empty_profile(self, profile_key: str) -> dict[str, Any]:
        """构造一份空用户画像数据。"""
        return {
            "profile_key": profile_key,
            "trip_count": 0,
            "city_counts": {},
            "transportation_counts": {},
            "accommodation_counts": {},
            "preference_counts": {},
            "planning_mode_counts": {},
            "memory_mode_counts": {},
            "summary": EMPTY_PROFILE_SUMMARY,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }

    def _decode_profile(self, data: dict[str, Any]) -> dict[str, Any]:
        """把 SQLite 行数据解码成画像 dict。"""
        return {
            "profile_key": data["profile_key"],
            "trip_count": int(data.get("trip_count") or 0),
            "city_counts": self._loads(data.get("city_counts_json")),
            "transportation_counts": self._loads(data.get("transportation_counts_json")),
            "accommodation_counts": self._loads(data.get("accommodation_counts_json")),
            "preference_counts": self._loads(data.get("preference_counts_json")),
            "planning_mode_counts": self._loads(data.get("planning_mode_counts_json")),
            "memory_mode_counts": self._loads(data.get("memory_mode_counts_json")),
            "summary": data.get("summary") or "",
            "updated_at": data.get("updated_at") or "",
        }

    def _save_profile(self, profile: dict[str, Any]) -> None:
        """把画像 dict 写回 SQLite，已存在时覆盖更新。"""
        # 画像只有一条默认记录，用 upsert 保持更新逻辑简单。
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_profile_memory (
                    profile_key, trip_count, city_counts_json,
                    transportation_counts_json, accommodation_counts_json,
                    preference_counts_json, planning_mode_counts_json,
                    memory_mode_counts_json, summary, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(profile_key) DO UPDATE SET
                    trip_count = excluded.trip_count,
                    city_counts_json = excluded.city_counts_json,
                    transportation_counts_json = excluded.transportation_counts_json,
                    accommodation_counts_json = excluded.accommodation_counts_json,
                    preference_counts_json = excluded.preference_counts_json,
                    planning_mode_counts_json = excluded.planning_mode_counts_json,
                    memory_mode_counts_json = excluded.memory_mode_counts_json,
                    summary = excluded.summary,
                    updated_at = excluded.updated_at
                """,
                (
                    profile["profile_key"],
                    profile["trip_count"],
                    self._dumps(profile["city_counts"]),
                    self._dumps(profile["transportation_counts"]),
                    self._dumps(profile["accommodation_counts"]),
                    self._dumps(profile["preference_counts"]),
                    self._dumps(profile["planning_mode_counts"]),
                    self._dumps(profile["memory_mode_counts"]),
                    profile["summary"],
                    profile["updated_at"],
                ),
            )

    def _build_summary(self, profile: dict[str, Any]) -> str:
        """把画像统计压缩成给模型阅读的中文摘要。"""
        # 把统计计数压缩成几行自然语言，方便直接注入 Memory section。
        if profile["trip_count"] <= 0:
            return EMPTY_PROFILE_SUMMARY

        lines = [f"用户画像摘要: 已累计 {profile['trip_count']} 次历史规划。"]
        self._append_top_line(lines, "常去城市", profile["city_counts"])
        self._append_top_line(lines, "常用交通方式", profile["transportation_counts"])
        self._append_top_line(lines, "常用住宿偏好", profile["accommodation_counts"])
        self._append_top_line(lines, "常见旅行偏好", profile["preference_counts"])
        self._append_top_line(lines, "常用规划模式", profile["planning_mode_counts"])
        self._append_top_line(lines, "记忆使用倾向", profile["memory_mode_counts"])

        tendencies = self._infer_tendencies(profile)
        if tendencies:
            lines.append(f"- 稳定倾向: {'、'.join(tendencies)}。")
        return "\n".join(lines)

    def _infer_tendencies(self, profile: dict[str, Any]) -> list[str]:
        """根据统计结果推断少量稳定旅行倾向。"""
        # 根据累计统计推断稳定偏好，避免只把原始计数塞给模型。
        tendencies = []
        mode_counts = profile["planning_mode_counts"]
        memory_counts = profile["memory_mode_counts"]
        preferences = profile["preference_counts"]
        free_text = " ".join(preferences.keys())

        if mode_counts.get("budget") or any(word in free_text for word in ("预算", "省钱", "低价")):
            tendencies.append("预算优先")
        if mode_counts.get("relaxed") or any(word in free_text for word in ("休闲", "轻松", "慢节奏")):
            tendencies.append("偏轻松行程")
        if mode_counts.get("family") or any(word in free_text for word in ("亲子", "老人", "家庭")):
            tendencies.append("家庭友好")
        if memory_counts.get("avoid_repeats"):
            tendencies.append("经常避免重复景点")
        return tendencies

    def _append_top_line(self, lines: list[str], label: str, counts: dict[str, int]) -> None:
        """把某类 top 统计追加成一行摘要文本。"""
        top_items = self._top_counts(counts)
        if top_items:
            lines.append(f"- {label}: {'、'.join(top_items)}。")

    def _top_counts(self, counts: dict[str, int], limit: int = 5) -> list[str]:
        """取出现次数最多的若干项，并格式化为“名称(次数)”文本。"""
        counter = Counter(counts)
        return [f"{name}({count}次)" for name, count in counter.most_common(limit) if name]

    def _increment(self, counts: dict[str, int], key: Any) -> None:
        """安全地给某个统计项加一。"""
        if key is None:
            return
        normalized = str(key).strip()
        if not normalized:
            return
        counts[normalized] = int(counts.get(normalized, 0)) + 1

    def _loads(self, value: str | None) -> dict[str, int]:
        """读取 JSON 计数字段，异常时返回空 dict。"""
        if not value:
            return {}
        try:
            data = json.loads(value)
            if not isinstance(data, dict):
                return {}
            return {str(key): int(count) for key, count in data.items()}
        except Exception:
            return {}

    def _dumps(self, value: dict[str, int]) -> str:
        """把计数字典序列化成稳定 JSON 字符串。"""
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
