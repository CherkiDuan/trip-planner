from app.models.schemas import TripRequest, TripPlan
from app.services.fallback_plan import create_fallback_trip_plan


def test_create_fallback_trip_plan_shape():
    request = TripRequest(
        city="北京",
        start_date="2026-05-01",
        end_date="2026-05-03",
        travel_days=3,
        transportation="公共交通",
        accommodation="经济型酒店",
        preferences=["历史文化"],
        free_text_input="",
    )

    plan = create_fallback_trip_plan(request)

    assert isinstance(plan, TripPlan)
    assert plan.city == "北京"
    assert len(plan.days) == 3
    assert all(len(day.attractions) == 2 for day in plan.days)
    assert all(len(day.meals) == 3 for day in plan.days)
    assert plan.budget is not None

