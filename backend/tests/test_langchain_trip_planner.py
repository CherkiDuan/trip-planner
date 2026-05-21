from app.agents.langchain_trip_planner_agent import LangChainTripPlanner
from app.models.schemas import TripRequest


def test_parse_response_json_code_block():
    planner = LangChainTripPlanner.__new__(LangChainTripPlanner)
    request = TripRequest(
        city="上海",
        start_date="2026-06-01",
        end_date="2026-06-01",
        travel_days=1,
        transportation="公共交通",
        accommodation="经济型酒店",
        preferences=[],
        free_text_input="",
    )
    response = """```json
{
  "city": "上海",
  "start_date": "2026-06-01",
  "end_date": "2026-06-01",
  "days": [{
    "date": "2026-06-01",
    "day_index": 0,
    "description": "城市经典游",
    "transportation": "公共交通",
    "accommodation": "经济型酒店",
    "attractions": [{
      "name": "外滩",
      "address": "上海市黄浦区",
      "location": {"longitude": 121.490317, "latitude": 31.241701},
      "visit_duration": 120,
      "description": "城市地标",
      "category": "景点",
      "ticket_price": 0
    }],
    "meals": [
      {"type": "breakfast", "name": "早餐", "description": "本地早餐", "estimated_cost": 30},
      {"type": "lunch", "name": "午餐", "description": "本地午餐", "estimated_cost": 60},
      {"type": "dinner", "name": "晚餐", "description": "本地晚餐", "estimated_cost": 90}
    ]
  }],
  "weather_info": [],
  "overall_suggestions": "提前确认开放时间",
  "budget": {
    "total_attractions": 0,
    "total_hotels": 0,
    "total_meals": 180,
    "total_transportation": 20,
    "total": 200
  }
}
```"""

    plan = planner._parse_response(response, request)

    assert plan.city == "上海"
    assert len(plan.days) == 1
    assert plan.days[0].attractions[0].name == "外滩"


def test_parse_response_normalizes_common_model_output_drifts():
    planner = LangChainTripPlanner.__new__(LangChainTripPlanner)
    request = TripRequest(
        city="北京",
        start_date="2026-06-01",
        end_date="2026-06-01",
        travel_days=1,
        transportation="公共交通",
        accommodation="经济型酒店",
        preferences=[],
        free_text_input="",
    )
    response = """{
  "city": "北京",
  "start_date": "2026-06-01",
  "end_date": "2026-06-01",
  "days": [{
    "date": "2026-06-01",
    "day_index": 0,
    "description": "轻量行程",
    "transportation": "公共交通",
    "accommodation": "经济型酒店",
    "hotel": {
      "name": "测试酒店",
      "address": "北京市东城区",
      "price_range": 300,
      "rating": 4.3,
      "distance": "距离景点2公里",
      "type": "经济型酒店",
      "estimated_cost": 300
    },
    "attractions": [{
      "name": "测试景点",
      "address": "北京市东城区",
      "location": {"longitude": 116.397128, "latitude": 39.916527},
      "visit_duration": 120,
      "description": "测试景点描述",
      "category": "景点",
      "poi_id": "B0001",
      "ticket_price": 0
    }],
    "meals": [
      {"type": "breakfast", "name": "早餐", "description": "本地早餐", "estimated_cost": 30},
      {"type": "lunch", "name": "午餐", "description": "本地午餐", "estimated_cost": 60},
      {"type": "dinner", "name": "晚餐", "description": "本地晚餐", "estimated_cost": 90}
    ]
  }],
  "weather_info": [{
    "date": "2026-06-01",
    "day_weather": "晴",
    "night_weather": "多云",
    "day_temp": "18",
    "night_temp": "9",
    "wind_direction": "南风",
    "wind_power": "1-3级"
  }],
  "overall_suggestions": "提前确认开放时间",
  "budget": {
    "total_attractions": 0.0,
    "total_hotels": 300.8,
    "total_meals": 180.2,
    "total_transportation": 20.0,
    "total": 500.9
  }
}"""

    plan = planner._parse_response(response, request)

    assert plan.days[0].hotel.rating == "4.3"
    assert plan.days[0].hotel.price_range == "300"
    assert plan.weather_info[0].day_temp == 18
    assert plan.weather_info[0].night_temp == 9
    assert plan.budget.total_hotels == 300
    assert plan.days[0].attractions[0].poi_id == ""


def test_plan_trip_raises_when_agent_unavailable():
    planner = LangChainTripPlanner.__new__(LangChainTripPlanner)
    planner.agent = None
    planner.initialization_error = "No module named 'langchain'"
    planner.settings = type("Settings", (), {"planning_mode": "default"})()

    request = TripRequest(
        city="北京",
        start_date="2026-05-01",
        end_date="2026-05-02",
        travel_days=2,
        transportation="公共交通",
        accommodation="经济型酒店",
        preferences=[],
        free_text_input="",
    )

    try:
        planner.plan_trip(request)
    except RuntimeError as exc:
        assert "LangChain Agent 初始化失败" in str(exc)
        assert "No module named 'langchain'" in str(exc)
    else:
        raise AssertionError("Agent unavailable should raise RuntimeError")


def test_run_agent_sets_rag_provider_context(monkeypatch):
    seen = {}

    class FakeAgent:
        def invoke(self, _input_dict, context=None):
            seen["context"] = context
            return {"messages": [type("Message", (), {"content": "{}"})()]}

    def fake_set_provider(provider):
        seen["provider"] = provider
        return "token"

    def fake_reset_provider(token):
        seen["reset"] = token

    import app.agents.langchain_trip_planner_agent as planner_module

    monkeypatch.setattr(planner_module, "set_current_rag_provider", fake_set_provider)
    monkeypatch.setattr(planner_module, "reset_current_rag_provider", fake_reset_provider)

    planner = LangChainTripPlanner.__new__(LangChainTripPlanner)
    planner.agent = FakeAgent()

    planner._run_agent("query", "default", True, "milvus")

    assert seen["provider"] == "milvus"
    assert seen["reset"] == "token"
    assert seen["context"]["knowledge_vector_store"] == "milvus"


def test_build_planning_query_uses_context_builder(monkeypatch):
    seen = {}

    class FakeContextBuilder:
        def build(self, request, mode, skill_guidance=""):
            seen["request"] = request
            seen["mode"] = mode
            seen["skill_guidance"] = skill_guidance
            return "built planning context"

    import app.agents.langchain_trip_planner_agent as planner_module

    monkeypatch.setattr(planner_module, "PlanningContextBuilder", FakeContextBuilder)
    monkeypatch.setattr(
        planner_module,
        "build_skill_guidance",
        lambda request, mode: f"skills for {request.city}-{mode}",
    )

    planner = LangChainTripPlanner.__new__(LangChainTripPlanner)
    request = TripRequest(
        city="北京",
        start_date="2026-05-01",
        end_date="2026-05-02",
        travel_days=2,
        transportation="公共交通",
        accommodation="经济型酒店",
        preferences=[],
        free_text_input="",
    )

    query = planner._build_planning_query(request, "culture")

    assert query == "built planning context"
    assert seen["request"] is request
    assert seen["mode"] == "culture"
    assert seen["skill_guidance"] == "skills for 北京-culture"


def test_build_planning_query_falls_back_when_skill_guidance_fails(monkeypatch):
    seen = {}

    class FakeContextBuilder:
        def build(self, request, mode, skill_guidance=""):
            seen["skill_guidance"] = skill_guidance
            return "built planning context"

    import app.agents.langchain_trip_planner_agent as planner_module

    monkeypatch.setattr(planner_module, "PlanningContextBuilder", FakeContextBuilder)
    monkeypatch.setattr(
        planner_module,
        "build_skill_guidance",
        lambda _request, _mode: (_ for _ in ()).throw(RuntimeError("skill failed")),
    )

    planner = LangChainTripPlanner.__new__(LangChainTripPlanner)
    request = TripRequest(
        city="北京",
        start_date="2026-05-01",
        end_date="2026-05-02",
        travel_days=2,
        transportation="公共交通",
        accommodation="经济型酒店",
        preferences=[],
        free_text_input="",
    )

    query = planner._build_planning_query(request, "culture")

    assert query == "built planning context"
    assert seen["skill_guidance"] == ""


def test_schema_validation_failure_logs_error_summary(monkeypatch):
    messages = []

    class FakeLogger:
        def info(self, message, *args):
            messages.append(message.format(*args))

        def warning(self, message, *args):
            messages.append(message.format(*args))

    import app.agents.langchain_trip_planner_agent as planner_module

    monkeypatch.setattr(planner_module, "logger", FakeLogger())

    planner = LangChainTripPlanner.__new__(LangChainTripPlanner)
    request = TripRequest(
        city="北京",
        start_date="2026-06-01",
        end_date="2026-06-01",
        travel_days=1,
        transportation="公共交通",
        accommodation="经济型酒店",
        preferences=[],
        free_text_input="",
    )
    response = """{
  "city": "北京",
  "start_date": "2026-06-01",
  "end_date": "2026-06-01",
  "days": [],
  "weather_info": [],
  "budget": null
}"""

    try:
        planner._parse_response(response, request)
    except Exception:
        pass
    else:
        raise AssertionError("schema validation should fail")

    assert any("[normalize] event=completed" in message for message in messages)
    assert any("[schema] event=validation_failed" in message for message in messages)
