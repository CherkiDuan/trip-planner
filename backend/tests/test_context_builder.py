from app.agents.context import PlanningContextBuilder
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


def test_context_builder_outputs_required_sections():
    builder = PlanningContextBuilder(
        memory_context_provider=lambda _request, _mode: "旅行记忆上下文:\n- 用户过去在北京去过故宫博物院。"
    )
    context = builder.build(
        make_request(memory_mode="avoid_repeats"),
        "culture",
        skill_guidance="### 文化深度游路线\n- 先安排核心博物馆。",
    )

    for title in builder.section_titles:
        assert f"## {title}" in context
    assert "旅行记忆上下文" in context
    assert "文化深度游路线" in context


def test_context_builder_keeps_knowledge_disabled_instruction():
    context = PlanningContextBuilder().build(
        make_request(knowledge_enabled=False, memory_enabled=False),
        "default",
    )

    assert "知识库要求: 不要调用旅行知识库工具。" in context
    assert "请调用 travel_knowledge_search 补充旅行建议。" not in context


def test_context_builder_skips_memory_when_memory_mode_none():
    def fail_if_called(_request, _mode):
        raise AssertionError("memory provider should not be called")

    context = PlanningContextBuilder(memory_context_provider=fail_if_called).build(
        make_request(memory_mode="none"),
        "default",
    )

    assert "## Memory\n无\n\n## Skills" in context


def test_context_builder_skips_memory_when_memory_disabled():
    def fail_if_called(_request, _mode):
        raise AssertionError("memory provider should not be called")

    context = PlanningContextBuilder(memory_context_provider=fail_if_called).build(
        make_request(memory_enabled=False, memory_mode="avoid_repeats"),
        "default",
    )

    assert "## Memory\n无\n\n## Skills" in context


def test_context_builder_accepts_multilayer_memory_summary():
    context = PlanningContextBuilder(
        memory_context_provider=lambda _request, _mode: (
            "短期记忆摘要:\n- 最近一次同条件规划偏好: 历史文化。\n"
            "长期情景记忆:\n- 用户过去在北京去过故宫博物院。\n"
            "长期语义记忆:\n用户画像摘要: 已累计 1 次历史规划。"
        )
    ).build(make_request(memory_mode="avoid_repeats"), "culture")

    assert "短期记忆摘要" in context
    assert "长期情景记忆" in context
    assert "用户画像摘要" in context


def test_context_builder_uses_default_vector_store_label():
    context = PlanningContextBuilder().build(
        make_request(memory_enabled=False, knowledge_vector_store=None),
        "default",
    )

    assert "知识库向量库: 后端默认" in context


def test_context_builder_uses_none_for_empty_free_text_input():
    context = PlanningContextBuilder().build(
        make_request(memory_enabled=False, free_text_input=""),
        "default",
    )

    assert "额外要求: 无" in context


def test_context_builder_renders_skills_section_when_guidance_present():
    context = PlanningContextBuilder().build(
        make_request(memory_enabled=False),
        "culture",
        skill_guidance="### 文化深度游路线\n- 上午先安排核心景点。",
    )

    assert "## Skills\n### 文化深度游路线\n- 上午先安排核心景点。" in context


def test_context_builder_uses_none_when_skill_guidance_empty():
    context = PlanningContextBuilder().build(
        make_request(memory_enabled=False),
        "default",
        skill_guidance="",
    )

    assert "## Skills\n无\n\n## Output Schema" in context


def test_context_builder_summarizes_sections_without_changing_rendered_context():
    builder = PlanningContextBuilder(memory_context_provider=lambda _request, _mode: "短期记忆摘要:\n- A")
    sections = builder.build_sections(
        make_request(memory_mode="avoid_repeats"),
        "default",
        skill_guidance="",
    )
    rendered_from_sections = builder.render_sections(sections)
    rendered_direct = builder.build(
        make_request(memory_mode="avoid_repeats"),
        "default",
        skill_guidance="",
    )
    summaries = builder.summarize_sections(sections)
    by_title = {item.title: item for item in summaries}

    assert rendered_from_sections == rendered_direct
    assert by_title["Memory"].is_none is False
    assert by_title["Skills"].is_none is True
    assert by_title["Skills"].is_empty is False
