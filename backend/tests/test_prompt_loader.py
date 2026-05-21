from app.utils.prompt_loader import load_rag_prompt, load_trip_planner_prompt


def test_load_trip_planner_prompt_default():
    prompt = load_trip_planner_prompt("default")
    assert "智能旅行规划助手" in prompt
    assert "通用旅行规划" in prompt


def test_load_trip_planner_prompt_fallback_mode():
    prompt = load_trip_planner_prompt("unknown-mode")
    assert "通用旅行规划" in prompt


def test_load_rag_prompt():
    prompt = load_rag_prompt()
    assert "{input}" in prompt
    assert "{context}" in prompt

