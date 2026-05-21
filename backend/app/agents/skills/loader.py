"""
从 SKILL.md 读取 skill metadata 和正文。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from .models import LoadedSkill, SkillMetadata, SkillTriggerSet


class SkillLoadError(ValueError):
    """skill 文件格式不符合约定时抛出的轻量异常。"""

    pass


class SkillLoader:
    """负责读取 SKILL.md 的 front matter 和正文，并转换成内部 skill 模型。"""

    def load_metadata(self, path: Path) -> SkillMetadata:
        """只加载 skill 元数据。

        registry 列表和 selector 打分只需要 front matter，不需要读取正文注入 prompt。
        """
        # 只读取元信息，用于列表展示和 selector 打分，不加载正文。
        front_matter, _body = self._read_skill_file(path)
        return self._build_metadata(path, front_matter)

    def load_skill(self, path: Path) -> LoadedSkill:
        """加载完整 skill，包括元数据和 markdown 正文。"""
        # 注入 prompt 时才需要正文；正文为空说明 skill 不能真正指导模型。
        front_matter, body = self._read_skill_file(path)
        metadata = self._build_metadata(path, front_matter)
        if not body.strip():
            raise SkillLoadError(f"skill 正文为空: {path}")
        return LoadedSkill(metadata=metadata, body=body.strip())

    def _read_skill_file(self, path: Path) -> tuple[dict[str, Any], str]:
        """读取一个 SKILL.md，并拆分 YAML front matter 与正文。"""
        # skill 文件采用 YAML front matter + markdown 正文的结构。
        text = path.read_text(encoding="utf-8")
        match = re.match(r"^---\s*\r?\n(.*?)\r?\n---\s*\r?\n?(.*)$", text, re.S)
        if not match:
            raise SkillLoadError(f"skill 缺少合法 front matter: {path}")

        try:
            front_matter = yaml.safe_load(match.group(1)) or {}
        except yaml.YAMLError as exc:
            raise SkillLoadError(f"skill front matter 解析失败: {path}") from exc

        if not isinstance(front_matter, dict):
            raise SkillLoadError(f"skill front matter 必须为对象: {path}")

        return front_matter, match.group(2)

    def _build_metadata(self, path: Path, front_matter: dict[str, Any]) -> SkillMetadata:
        """把 front matter 转换成 SkillMetadata。"""
        # front matter 决定 skill 的开关、优先级、fallback 和 selector 触发条件。
        skill_id = path.parent.name
        name = self._require_string(front_matter, "name", path)
        description = self._require_string(front_matter, "description", path)
        priority = self._parse_int(front_matter.get("priority", 0), "priority", path)
        enabled = self._parse_bool(front_matter.get("enabled", True))
        fallback = self._parse_bool(front_matter.get("fallback", False))

        primary_raw = front_matter.get("primary_triggers", {})
        secondary_raw = front_matter.get("secondary_triggers", {})
        if not isinstance(primary_raw, dict):
            raise SkillLoadError(f"skill primary_triggers 必须为对象: {path}")
        if not isinstance(secondary_raw, dict):
            raise SkillLoadError(f"skill secondary_triggers 必须为对象: {path}")
        if "min_days" in primary_raw or "max_days" in primary_raw:
            raise SkillLoadError(f"skill primary_triggers 不允许 min_days/max_days: {path}")

        primary_triggers = self._parse_trigger_set(
            primary_raw,
            path,
            section_name="primary_triggers",
            allow_days=False,
        )
        secondary_triggers = self._parse_trigger_set(
            secondary_raw,
            path,
            section_name="secondary_triggers",
            allow_days=True,
        )

        if (
            secondary_triggers.min_days is not None
            and secondary_triggers.max_days is not None
            and secondary_triggers.min_days > secondary_triggers.max_days
        ):
            raise SkillLoadError(f"skill 天数区间非法: {path}")

        return SkillMetadata(
            skill_id=skill_id,
            name=name,
            description=description,
            priority=priority,
            enabled=enabled,
            fallback=fallback,
            primary_triggers=primary_triggers,
            secondary_triggers=secondary_triggers,
            path=path,
        )

    def _parse_trigger_set(
        self,
        data: dict[str, Any],
        path: Path,
        section_name: str,
        allow_days: bool,
    ) -> SkillTriggerSet:
        """解析 primary_triggers 或 secondary_triggers 配置。"""
        # primary_triggers 用于第一道门禁；secondary_triggers 用于排序增强，可包含天数范围。
        planning_modes = self._parse_string_list(
            data.get("planning_modes", []),
            f"{section_name}.planning_modes",
            path,
        )
        transportation_any = self._parse_string_list(
            data.get("transportation_any", []),
            f"{section_name}.transportation_any",
            path,
        )
        preferences_any = self._parse_string_list(
            data.get("preferences_any", []),
            f"{section_name}.preferences_any",
            path,
        )
        keywords_any = self._parse_string_list(
            data.get("keywords_any", []),
            f"{section_name}.keywords_any",
            path,
        )

        min_days = None
        max_days = None
        if allow_days:
            min_days = self._parse_optional_int(
                data.get("min_days"),
                f"{section_name}.min_days",
                path,
            )
            max_days = self._parse_optional_int(
                data.get("max_days"),
                f"{section_name}.max_days",
                path,
            )

        return SkillTriggerSet(
            planning_modes=planning_modes,
            transportation_any=transportation_any,
            preferences_any=preferences_any,
            keywords_any=keywords_any,
            min_days=min_days,
            max_days=max_days,
        )

    def _require_string(self, data: dict[str, Any], key: str, path: Path) -> str:
        """读取必填字符串字段，缺失或为空时抛出格式错误。"""
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            raise SkillLoadError(f"skill 缺少字段 {key}: {path}")
        return value.strip()

    def _parse_string_list(
        self,
        value: Any,
        field_name: str,
        path: Path,
    ) -> tuple[str, ...]:
        """读取 front matter 中的字符串数组字段。"""
        if value in (None, ""):
            return ()
        if not isinstance(value, list):
            raise SkillLoadError(f"skill {field_name} 必须为数组: {path}")
        items: list[str] = []
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise SkillLoadError(f"skill {field_name} 仅支持非空字符串: {path}")
            items.append(item.strip())
        return tuple(items)

    def _parse_bool(self, value: Any) -> bool:
        """把 YAML 中可能出现的字符串/布尔值解析成 bool。"""
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"true", "1", "yes", "on"}:
                return True
            if normalized in {"false", "0", "no", "off"}:
                return False
        return bool(value)

    def _parse_int(self, value: Any, field_name: str, path: Path) -> int:
        """把字段解析成整数，失败时给出带路径的 skill 错误。"""
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise SkillLoadError(f"skill {field_name} 必须为整数: {path}") from exc

    def _parse_optional_int(self, value: Any, field_name: str, path: Path) -> int | None:
        """解析可选整数字段，空值表示未配置。"""
        if value in (None, ""):
            return None
        return self._parse_int(value, field_name, path)
