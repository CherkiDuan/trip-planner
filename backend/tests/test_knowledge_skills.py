from pathlib import Path
from types import SimpleNamespace

import yaml

import app.agents.skills as skills_module
import app.agents.skills.registry as registry_module
from app.agents.skills import SkillComposer, SkillLoader, SkillRegistry, SkillSelector
from app.agents.skills.loader import SkillLoadError
from app.agents.skills.models import LoadedSkill, SkillMetadata, SkillTriggerSet
from app.models.schemas import TripRequest


def make_request(**overrides):
    data = {
        "city": "北京",
        "start_date": "2026-05-01",
        "end_date": "2026-05-02",
        "travel_days": 2,
        "transportation": "公共交通",
        "accommodation": "经济型酒店",
        "preferences": [],
        "free_text_input": "",
    }
    data.update(overrides)
    return TripRequest(**data)


def write_skill(root: Path, skill_id: str, front_matter: dict, body: str) -> Path:
    skill_dir = root / skill_id
    skill_dir.mkdir(parents=True, exist_ok=True)
    skill_path = skill_dir / "SKILL.md"
    payload = yaml.safe_dump(front_matter, allow_unicode=True, sort_keys=False)
    skill_path.write_text(f"---\n{payload}---\n{body}\n", encoding="utf-8")
    return skill_path


def make_skill_metadata(
    skill_id: str,
    *,
    priority: int = 0,
    enabled: bool = True,
    fallback: bool = False,
    primary_triggers: SkillTriggerSet | None = None,
    secondary_triggers: SkillTriggerSet | None = None,
) -> SkillMetadata:
    return SkillMetadata(
        skill_id=skill_id,
        name=skill_id,
        description=f"{skill_id} description",
        priority=priority,
        enabled=enabled,
        fallback=fallback,
        primary_triggers=primary_triggers or SkillTriggerSet(),
        secondary_triggers=secondary_triggers or SkillTriggerSet(),
        path=Path(f"/tmp/{skill_id}/SKILL.md"),
    )


def test_skill_loader_parses_new_front_matter(tmp_path):
    skill_path = write_skill(
        tmp_path,
        "budget_public_transport",
        {
            "name": "预算型公共交通路线",
            "description": "适合预算优先与公共交通出行。",
            "enabled": True,
            "priority": 5,
            "fallback": False,
            "primary_triggers": {
                "planning_modes": ["budget"],
                "keywords_any": ["预算"],
            },
            "secondary_triggers": {
                "transportation_any": ["公共交通"],
                "keywords_any": ["低门票"],
                "min_days": 1,
                "max_days": 3,
            },
        },
        "- 优先地铁与公交。",
    )

    metadata = SkillLoader().load_metadata(skill_path)

    assert metadata.skill_id == "budget_public_transport"
    assert metadata.name == "预算型公共交通路线"
    assert metadata.priority == 5
    assert metadata.fallback is False
    assert metadata.primary_triggers.planning_modes == ("budget",)
    assert metadata.primary_triggers.keywords_any == ("预算",)
    assert metadata.secondary_triggers.transportation_any == ("公共交通",)
    assert metadata.secondary_triggers.min_days == 1
    assert metadata.secondary_triggers.max_days == 3


def test_skill_loader_rejects_day_range_in_primary_triggers(tmp_path):
    skill_path = write_skill(
        tmp_path,
        "bad_skill",
        {
            "name": "错误技能",
            "description": "不应通过解析。",
            "enabled": True,
            "priority": 1,
            "fallback": False,
            "primary_triggers": {
                "keywords_any": ["预算"],
                "min_days": 1,
            },
            "secondary_triggers": {},
        },
        "- 正文。",
    )

    try:
        SkillLoader().load_metadata(skill_path)
    except SkillLoadError as exc:
        assert "primary_triggers" in str(exc)
        assert "min_days" in str(exc)
    else:
        raise AssertionError("primary_triggers 中的 min_days 应该报错")


def test_skill_registry_skips_malformed_skill_with_warning(tmp_path, monkeypatch):
    warnings = []

    write_skill(
        tmp_path,
        "valid_skill",
        {
            "name": "有效技能",
            "description": "正常读取。",
            "enabled": True,
            "priority": 1,
            "fallback": False,
            "primary_triggers": {"keywords_any": ["历史"]},
            "secondary_triggers": {},
        },
        "- 正常正文。",
    )
    broken_dir = tmp_path / "broken_skill"
    broken_dir.mkdir(parents=True, exist_ok=True)
    (broken_dir / "SKILL.md").write_text("---\nname: bad\nprimary_triggers: [\n---\nbody", encoding="utf-8")

    monkeypatch.setattr(
        registry_module,
        "logger",
        SimpleNamespace(warning=lambda message, *args: warnings.append(message.format(*args))),
    )

    registry = SkillRegistry(skills_root=tmp_path)
    skills = registry.list_skills()

    assert [skill.skill_id for skill in skills] == ["valid_skill"]
    assert warnings
    assert "broken_skill" in warnings[0]


def test_skill_selector_primary_gate_matches_culture_only():
    selector = SkillSelector(top_n=2)
    skills = [
        make_skill_metadata("default_city_daytrip", fallback=True),
        make_skill_metadata(
            "culture_depth_route",
            priority=5,
            primary_triggers=SkillTriggerSet(
                planning_modes=("culture",),
                preferences_any=("历史文化", "艺术"),
                keywords_any=("博物馆", "历史", "文化", "深度游", "人文", "展览", "古迹"),
            ),
            secondary_triggers=SkillTriggerSet(min_days=1, max_days=6),
        ),
        make_skill_metadata(
            "budget_public_transport",
            priority=5,
            primary_triggers=SkillTriggerSet(
                planning_modes=("budget",),
                keywords_any=("预算", "省钱"),
            ),
            secondary_triggers=SkillTriggerSet(
                transportation_any=("公共交通",),
                min_days=1,
                max_days=5,
            ),
        ),
    ]

    selected = selector.select(
        make_request(preferences=["历史文化"], planning_mode="culture"),
        "culture",
        skills,
    )

    assert [skill.skill_id for skill in selected] == ["culture_depth_route"]


def test_skill_selector_primary_gate_matches_budget_only():
    selector = SkillSelector(top_n=2)
    skills = [
        make_skill_metadata("default_city_daytrip", fallback=True),
        make_skill_metadata(
            "budget_public_transport",
            priority=5,
            primary_triggers=SkillTriggerSet(
                planning_modes=("budget",),
                keywords_any=("预算", "省钱", "性价比"),
            ),
            secondary_triggers=SkillTriggerSet(
                transportation_any=("公共交通", "地铁"),
                min_days=1,
                max_days=5,
            ),
        ),
        make_skill_metadata(
            "culture_depth_route",
            priority=5,
            primary_triggers=SkillTriggerSet(
                planning_modes=("culture",),
                keywords_any=("博物馆", "历史"),
            ),
        ),
    ]

    selected = selector.select(
        make_request(
            planning_mode="budget",
            transportation="公共交通",
            free_text_input="预算优先，尽量控制花费",
        ),
        "budget",
        skills,
    )

    assert [skill.skill_id for skill in selected] == ["budget_public_transport"]


def test_skill_selector_primary_gate_matches_family_only():
    selector = SkillSelector(top_n=2)
    skills = [
        make_skill_metadata("default_city_daytrip", fallback=True),
        make_skill_metadata(
            "family_elder_friendly",
            priority=5,
            primary_triggers=SkillTriggerSet(
                planning_modes=("family",),
                keywords_any=("老人", "儿童", "亲子", "无障碍", "腿脚不便", "父母", "爸妈"),
            ),
            secondary_triggers=SkillTriggerSet(
                keywords_any=("休息", "低强度", "轻松"),
                min_days=1,
                max_days=6,
            ),
        ),
        make_skill_metadata(
            "budget_public_transport",
            priority=5,
            primary_triggers=SkillTriggerSet(
                planning_modes=("budget",),
                keywords_any=("预算", "省钱"),
            ),
        ),
    ]

    selected = selector.select(
        make_request(free_text_input="带老人和儿童出行，希望无障碍更友好"),
        "default",
        skills,
    )

    assert [skill.skill_id for skill in selected] == ["family_elder_friendly"]


def test_skill_selector_primary_gate_matches_rainy_only():
    selector = SkillSelector(top_n=2)
    skills = [
        make_skill_metadata("default_city_daytrip", fallback=True),
        make_skill_metadata(
            "rainy_day_backup",
            priority=4,
            primary_triggers=SkillTriggerSet(
                keywords_any=("雨天", "下雨", "降雨", "天气不好"),
            ),
            secondary_triggers=SkillTriggerSet(
                keywords_any=("室内", "备选"),
                min_days=1,
                max_days=6,
            ),
        ),
        make_skill_metadata(
            "budget_public_transport",
            priority=5,
            primary_triggers=SkillTriggerSet(
                planning_modes=("budget",),
                keywords_any=("预算", "省钱"),
            ),
        ),
    ]

    selected = selector.select(
        make_request(free_text_input="如果下雨，希望准备室内备选方案"),
        "default",
        skills,
    )

    assert [skill.skill_id for skill in selected] == ["rainy_day_backup"]


def test_skill_selector_falls_back_only_when_no_primary_match():
    selector = SkillSelector(top_n=2)
    skills = [
        make_skill_metadata(
            "default_city_daytrip",
            fallback=True,
            secondary_triggers=SkillTriggerSet(min_days=1, max_days=2),
        ),
        make_skill_metadata(
            "culture_depth_route",
            priority=5,
            primary_triggers=SkillTriggerSet(
                planning_modes=("culture",),
                keywords_any=("博物馆",),
            ),
        ),
    ]

    selected = selector.select(
        make_request(
            planning_mode="default",
            transportation="步行",
            preferences=["城市漫步"],
            free_text_input="普通城市日游",
        ),
        "default",
        skills,
    )

    assert [skill.skill_id for skill in selected] == ["default_city_daytrip"]


def test_travel_days_alone_never_triggers_skill_selection():
    selector = SkillSelector(top_n=2)
    skills = [
        make_skill_metadata("default_city_daytrip", fallback=True),
        make_skill_metadata(
            "culture_depth_route",
            priority=5,
            primary_triggers=SkillTriggerSet(),
            secondary_triggers=SkillTriggerSet(min_days=1, max_days=6),
        ),
    ]

    selected = selector.select(make_request(travel_days=3), "default", skills)

    assert [skill.skill_id for skill in selected] == ["default_city_daytrip"]


def test_transportation_alone_does_not_trigger_budget_skill():
    selector = SkillSelector(top_n=2)
    skills = [
        make_skill_metadata("default_city_daytrip", fallback=True),
        make_skill_metadata(
            "budget_public_transport",
            priority=5,
            primary_triggers=SkillTriggerSet(
                planning_modes=("budget",),
                keywords_any=("预算", "省钱"),
            ),
            secondary_triggers=SkillTriggerSet(
                transportation_any=("公共交通",),
                min_days=1,
                max_days=5,
            ),
        ),
    ]

    selected = selector.select(
        make_request(transportation="公共交通", free_text_input="", preferences=[]),
        "default",
        skills,
    )

    assert [skill.skill_id for skill in selected] == ["default_city_daytrip"]


def test_selector_limits_result_count_to_two_after_primary_gate():
    selector = SkillSelector(top_n=2)
    skills = [
        make_skill_metadata("default_city_daytrip", fallback=True),
        make_skill_metadata(
            "budget_public_transport",
            priority=5,
            primary_triggers=SkillTriggerSet(
                planning_modes=("budget",),
                keywords_any=("预算",),
            ),
            secondary_triggers=SkillTriggerSet(
                transportation_any=("公共交通",),
                keywords_any=("低门票",),
            ),
        ),
        make_skill_metadata(
            "culture_depth_route",
            priority=4,
            primary_triggers=SkillTriggerSet(
                keywords_any=("博物馆",),
            ),
            secondary_triggers=SkillTriggerSet(
                keywords_any=("展览",),
            ),
        ),
        make_skill_metadata(
            "rainy_day_backup",
            priority=6,
            primary_triggers=SkillTriggerSet(
                keywords_any=("下雨",),
            ),
            secondary_triggers=SkillTriggerSet(
                keywords_any=("室内", "备选"),
            ),
        ),
    ]

    selected = selector.select(
        make_request(
            planning_mode="budget",
            transportation="公共交通",
            free_text_input="预算优先，如果下雨就改室内，也想看博物馆展览",
        ),
        "budget",
        skills,
    )

    assert len(selected) == 2
    assert [skill.skill_id for skill in selected] == [
        "budget_public_transport",
        "rainy_day_backup",
    ]


def test_selector_returns_single_skill_when_only_one_primary_match_exists():
    selector = SkillSelector(top_n=2)
    skills = [
        make_skill_metadata("default_city_daytrip", fallback=True),
        make_skill_metadata(
            "rainy_day_backup",
            priority=4,
            primary_triggers=SkillTriggerSet(
                keywords_any=("下雨",),
            ),
            secondary_triggers=SkillTriggerSet(
                keywords_any=("室内", "备选"),
            ),
        ),
        make_skill_metadata(
            "budget_public_transport",
            priority=5,
            primary_triggers=SkillTriggerSet(
                planning_modes=("budget",),
                keywords_any=("预算",),
            ),
        ),
    ]

    selected = selector.select(
        make_request(free_text_input="今天下雨，希望多安排室内点"),
        "default",
        skills,
    )

    assert [skill.skill_id for skill in selected] == ["rainy_day_backup"]


def test_selector_prefers_stronger_primary_over_stronger_secondary():
    selector = SkillSelector(top_n=2)
    skills = [
        make_skill_metadata("default_city_daytrip", fallback=True),
        make_skill_metadata(
            "strong_primary_skill",
            priority=1,
            primary_triggers=SkillTriggerSet(
                planning_modes=("budget",),
                preferences_any=("历史文化",),
            ),
        ),
        make_skill_metadata(
            "weak_primary_rich_secondary_skill",
            priority=10,
            primary_triggers=SkillTriggerSet(
                keywords_any=("预算",),
            ),
            secondary_triggers=SkillTriggerSet(
                transportation_any=("公共交通",),
                preferences_any=("历史文化",),
                keywords_any=("通勤方便", "少换乘", "低门票"),
                min_days=1,
                max_days=5,
            ),
        ),
    ]

    selected = selector.select(
        make_request(
            planning_mode="budget",
            preferences=["历史文化"],
            free_text_input="预算优先，希望通勤方便，少换乘，低门票",
        ),
        "budget",
        skills,
    )

    assert [skill.skill_id for skill in selected] == [
        "strong_primary_skill",
        "weak_primary_rich_secondary_skill",
    ]


def test_selector_prioritizes_planning_mode_match_over_keyword_only_primary():
    selector = SkillSelector(top_n=2)
    skills = [
        make_skill_metadata("default_city_daytrip", fallback=True),
        make_skill_metadata(
            "mode_matched_skill",
            priority=1,
            primary_triggers=SkillTriggerSet(
                planning_modes=("culture",),
            ),
        ),
        make_skill_metadata(
            "keyword_only_skill",
            priority=10,
            primary_triggers=SkillTriggerSet(
                keywords_any=("文化",),
            ),
            secondary_triggers=SkillTriggerSet(
                preferences_any=("历史文化",),
                keywords_any=("博物馆", "展览"),
                min_days=1,
                max_days=5,
            ),
        ),
    ]

    selected = selector.select(
        make_request(
            planning_mode="culture",
            preferences=["历史文化"],
            free_text_input="想去博物馆看文化展览",
        ),
        "culture",
        skills,
    )

    assert [skill.skill_id for skill in selected] == [
        "mode_matched_skill",
        "keyword_only_skill",
    ]


def test_primary_keyword_score_is_bounded():
    selector = SkillSelector(top_n=2)
    request = make_request(
        free_text_input="预算 省钱 低成本 便宜 控制花费 性价比",
        preferences=[],
    )
    context = selector._build_context(request, "default")
    triggers = SkillTriggerSet(
        keywords_any=("预算", "省钱", "低成本", "便宜", "控制花费", "性价比"),
    )

    assert selector._primary_score(triggers, context) == 4


def test_travel_days_secondary_cannot_overturn_primary_strength():
    selector = SkillSelector(top_n=2)
    skills = [
        make_skill_metadata("default_city_daytrip", fallback=True),
        make_skill_metadata(
            "mode_only_skill",
            priority=1,
            primary_triggers=SkillTriggerSet(
                planning_modes=("budget",),
            ),
        ),
        make_skill_metadata(
            "keyword_plus_days_skill",
            priority=10,
            primary_triggers=SkillTriggerSet(
                keywords_any=("预算",),
            ),
            secondary_triggers=SkillTriggerSet(
                transportation_any=("公共交通",),
                keywords_any=("通勤方便", "低门票"),
                min_days=1,
                max_days=5,
            ),
        ),
    ]

    selected = selector.select(
        make_request(
            planning_mode="budget",
            travel_days=3,
            free_text_input="预算优先，希望通勤方便，低门票",
        ),
        "budget",
        skills,
    )

    assert [skill.skill_id for skill in selected] == [
        "mode_only_skill",
        "keyword_plus_days_skill",
    ]


def test_fallback_skill_never_mixes_with_primary_matches():
    selector = SkillSelector(top_n=2)
    skills = [
        make_skill_metadata("default_city_daytrip", fallback=True, priority=100),
        make_skill_metadata(
            "culture_depth_route",
            priority=5,
            primary_triggers=SkillTriggerSet(
                planning_modes=("culture",),
            ),
        ),
    ]

    selected = selector.select(
        make_request(planning_mode="culture"),
        "culture",
        skills,
    )

    assert [skill.skill_id for skill in selected] == ["culture_depth_route"]


def test_skill_composer_only_loads_selected_skill_bodies():
    selected = [
        make_skill_metadata("culture_depth_route"),
        make_skill_metadata("rainy_day_backup"),
    ]
    loaded = {
        "culture_depth_route": LoadedSkill(
            metadata=selected[0],
            body="- 先安排核心博物馆。",
        ),
        "rainy_day_backup": LoadedSkill(
            metadata=selected[1],
            body="- 准备室内备选。",
        ),
    }
    calls = []

    class FakeLoader:
        def load_skill(self, path: Path) -> LoadedSkill:
            skill_id = path.parent.name
            calls.append(skill_id)
            return loaded[skill_id]

    guidance = SkillComposer(loader=FakeLoader(), char_limit=1200).compose(selected)

    assert calls == ["culture_depth_route", "rainy_day_backup"]
    assert "先安排核心博物馆" in guidance
    assert "准备室内备选" in guidance
    assert "default_city_daytrip" not in guidance


def test_skill_composer_truncates_guidance_when_exceeding_limit():
    selected = [make_skill_metadata("budget_public_transport")]

    class FakeLoader:
        def load_skill(self, _path: Path) -> LoadedSkill:
            return LoadedSkill(
                metadata=selected[0],
                body="- " + ("很长的正文" * 20),
            )

    guidance = SkillComposer(loader=FakeLoader(), char_limit=40).compose(selected)

    assert len(guidance) <= 40
    assert guidance.endswith("...")


def test_skill_selector_diagnostics_do_not_change_selection_result():
    selector = SkillSelector(top_n=2)
    skills = [
        make_skill_metadata("default_city_daytrip", fallback=True),
        make_skill_metadata(
            "budget_public_transport",
            priority=5,
            primary_triggers=SkillTriggerSet(planning_modes=("budget",), keywords_any=("预算",)),
            secondary_triggers=SkillTriggerSet(transportation_any=("公共交通",), min_days=1, max_days=5),
        ),
        make_skill_metadata(
            "culture_depth_route",
            priority=5,
            primary_triggers=SkillTriggerSet(planning_modes=("culture",), keywords_any=("博物馆",)),
        ),
    ]
    request = make_request(planning_mode="budget", transportation="公共交通", free_text_input="预算优先")

    selected = selector.select(request, "budget", skills)
    diagnostics = selector.select_with_diagnostics(request, "budget", skills)

    assert [skill.skill_id for skill in selected] == ["budget_public_transport"]
    assert [item.metadata.skill_id for item in diagnostics.selected] == ["budget_public_transport"]
    assert diagnostics.selected[0].primary_score > 0
    assert diagnostics.selected[0].secondary_score > 0
    assert diagnostics.blocked_by_primary_gate == 1
    assert diagnostics.fallback_used is False


def test_build_skill_guidance_logs_selection_summary(monkeypatch):
    messages = []

    class FakeLogger:
        def info(self, message, *args):
            messages.append(message.format(*args))

        def warning(self, message, *args):
            messages.append(message.format(*args))

    class FakeRegistry:
        def list_skills(self):
            return [
                make_skill_metadata("default_city_daytrip", fallback=True),
                make_skill_metadata(
                    "budget_public_transport",
                    priority=5,
                    primary_triggers=SkillTriggerSet(planning_modes=("budget",)),
                ),
            ]

    class FakeComposer:
        def compose(self, selected):
            return "guidance" if selected else ""

    monkeypatch.setattr(skills_module, "logger", FakeLogger())

    guidance = skills_module.build_skill_guidance(
        make_request(planning_mode="budget"),
        "budget",
        registry=FakeRegistry(),
        selector=SkillSelector(top_n=2),
        composer=FakeComposer(),
    )

    assert guidance == "guidance"
    assert any("[skills] event=selection" in message for message in messages)
    assert any("selected=budget_public_transport(primary=" in message for message in messages)
