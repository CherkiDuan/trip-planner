import types

import app.memory.travel_memory as travel_memory_module
from app.memory.profile_memory import EMPTY_PROFILE_SUMMARY
from app.memory.short_term import ShortTermMemoryService
from app.memory.travel_memory import TravelMemoryService
from app.models.schemas import TripPlan, TripRequest


def make_service(tmp_path):
    service = TravelMemoryService.__new__(TravelMemoryService)
    service.settings = types.SimpleNamespace(
        travel_memory_enabled=True,
        travel_memory_db_path=str(tmp_path / "travel_memory.sqlite3"),
    )
    service.db_path = tmp_path / "travel_memory.sqlite3"
    service._lock = __import__("threading").Lock()
    service._init_db()
    return service


def make_request(memory_mode="none", **overrides):
    data = {
        "city": "北京",
        "start_date": "2026-05-01",
        "end_date": "2026-05-02",
        "travel_days": 2,
        "transportation": "公共交通",
        "accommodation": "经济型酒店",
        "preferences": [],
        "free_text_input": "",
        "memory_mode": memory_mode,
        "revisit_attractions": ["故宫博物院"] if memory_mode == "revisit" else [],
    }
    data.update(overrides)
    return TripRequest(**data)


def make_plan():
    return TripPlan(
        city="北京",
        start_date="2026-05-01",
        end_date="2026-05-02",
        days=[
            {
                "date": "2026-05-01",
                "day_index": 0,
                "description": "经典行程",
                "transportation": "公共交通",
                "accommodation": "经济型酒店",
                "attractions": [
                    {
                        "name": "故宫博物院",
                        "address": "景山前街4号",
                        "location": {"longitude": 116.397, "latitude": 39.916},
                        "visit_duration": 180,
                        "description": "历史文化景点",
                        "poi_id": "B000A8UIN8",
                    }
                ],
                "meals": [],
            }
        ],
        weather_info=[],
        overall_suggestions="提前预约",
        budget=None,
    )


def test_save_trip_extracts_city_memory(tmp_path):
    service = make_service(tmp_path)

    trip_id = service.save_trip(make_request(), make_plan())
    memory = service.get_city_memory("北京")

    assert trip_id
    assert memory["attractions"][0]["name"] == "故宫博物院"
    assert "故宫博物院" in memory["summary"]


def test_memory_context_for_avoid_repeats_and_revisit(tmp_path):
    service = make_service(tmp_path)
    service.save_trip(make_request(), make_plan())

    avoid_context = service.build_memory_context(make_request("avoid_repeats"))
    revisit_context = service.build_memory_context(make_request("revisit"))

    assert "避免重复景点" in avoid_context
    assert "故宫博物院" in avoid_context
    assert "故地重游" in revisit_context
    assert "故宫博物院" in revisit_context


def test_memory_context_none_does_not_inject_long_term_memory(tmp_path):
    service = make_service(tmp_path)
    service.save_trip(make_request(), make_plan())

    assert service.build_memory_context(make_request("none")) == ""


def test_save_trip_updates_profile_summary(tmp_path):
    service = make_service(tmp_path)
    request = make_request(
        "avoid_repeats",
        preferences=["历史文化", "美食"],
        planning_mode="culture",
    )

    service.save_trip(request, make_plan(), planning_mode="culture")
    summary = service.get_profile_summary()

    assert "用户画像摘要" in summary
    assert "北京" in summary
    assert "公共交通" in summary
    assert "经济型酒店" in summary
    assert "历史文化" in summary
    assert "culture" in summary


def test_profile_summary_gracefully_degrades_without_history(tmp_path):
    service = make_service(tmp_path)

    assert service.get_profile_summary() == EMPTY_PROFILE_SUMMARY


def test_consolidator_failure_does_not_rollback_history(monkeypatch, tmp_path):
    class FailingConsolidator:
        def __init__(self, **_kwargs):
            pass

        def consolidate_successful_trip(self, **_kwargs):
            raise RuntimeError("profile update failed")

    monkeypatch.setattr(travel_memory_module, "TravelMemoryConsolidator", FailingConsolidator)
    service = make_service(tmp_path)

    trip_id = service.save_trip(make_request(), make_plan())

    assert trip_id
    assert service.get_history(trip_id)["plan"]["city"] == "北京"


def test_short_term_memory_requires_matching_key_fields():
    service = ShortTermMemoryService()
    request = make_request(
        "avoid_repeats",
        preferences=["历史文化"],
        free_text_input="少走路",
    )
    service.update_successful_trip(request, make_plan(), planning_mode="culture")

    matched = service.build_summary(request, planning_mode="culture")
    mismatched = service.build_summary(
        make_request("avoid_repeats", city="上海", preferences=["历史文化"]),
        planning_mode="culture",
    )

    assert "短期记忆摘要" in matched
    assert "故宫博物院" in matched
    assert mismatched == ""


def test_history_detail_and_delete(tmp_path):
    service = make_service(tmp_path)
    trip_id = service.save_trip(make_request(), make_plan())

    detail = service.get_history(trip_id)
    assert detail["plan"]["city"] == "北京"

    service.delete_history(trip_id)
    assert service.list_history() == []


def test_memory_context_logs_summary_without_changing_behavior(monkeypatch, tmp_path):
    service = make_service(tmp_path)
    service.save_trip(make_request(), make_plan())
    messages = []

    class FakeLogger:
        def info(self, message, *args):
            messages.append(message.format(*args))

        def warning(self, message, *args):
            messages.append(message.format(*args))

    monkeypatch.setattr(travel_memory_module, "logger", FakeLogger())

    context = service.build_memory_context(make_request("avoid_repeats"))

    assert "故宫博物院" in context
    assert any("[memory] event=context" in message for message in messages)
    assert any("reason=injected" in message for message in messages)
    assert any("episodic=True" in message for message in messages)
