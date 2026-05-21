"""旅行计划 fallback 生成器。"""

from datetime import datetime, timedelta

from ..models.schemas import Attraction, Budget, DayPlan, Location, Meal, TripPlan


def create_fallback_trip_plan(request) -> TripPlan:
    """在 Agent 或外部服务失败时生成基础可展示行程。

    这个函数不追求真实 POI 质量，只保证返回结构满足 TripPlan，
    让前端在异常场景下仍能展示一个最低限度的行程骨架。
    """
    start_date = datetime.strptime(request.start_date, "%Y-%m-%d")
    days = []

    for i in range(request.travel_days):
        # fallback 使用占位景点和餐饮，避免调用任何外部地图、RAG 或模型服务。
        current_date = start_date + timedelta(days=i)
        attractions = [
            Attraction(
                name=f"{request.city}经典景点{j + 1}",
                address=f"{request.city}市中心区域",
                location=Location(
                    longitude=116.4 + i * 0.01 + j * 0.005,
                    latitude=39.9 + i * 0.01 + j * 0.005,
                ),
                visit_duration=120,
                description=f"适合作为{request.city}旅行第{i + 1}天的基础景点安排。",
                category="景点",
                ticket_price=0,
            )
            for j in range(2)
        ]
        meals = [
            Meal(type="breakfast", name=f"第{i + 1}天早餐", description="当地特色早餐", estimated_cost=30),
            Meal(type="lunch", name=f"第{i + 1}天午餐", description="就近选择本地餐厅", estimated_cost=60),
            Meal(type="dinner", name=f"第{i + 1}天晚餐", description="体验城市特色菜", estimated_cost=90),
        ]
        days.append(
            DayPlan(
                date=current_date.strftime("%Y-%m-%d"),
                day_index=i,
                description=f"第{i + 1}天以城市经典游览为主,节奏适中。",
                transportation=request.transportation,
                accommodation=request.accommodation,
                attractions=attractions,
                meals=meals,
            )
        )

    total_meals = request.travel_days * 180
    # 预算只估餐饮基础费用，其它费用保持 0，避免伪造过多不可靠信息。
    return TripPlan(
        city=request.city,
        start_date=request.start_date,
        end_date=request.end_date,
        days=days,
        weather_info=[],
        overall_suggestions=f"这是为您生成的{request.city}{request.travel_days}日基础行程。建议出发前确认景点开放时间、天气和交通情况。",
        budget=Budget(
            total_attractions=0,
            total_hotels=0,
            total_meals=total_meals,
            total_transportation=0,
            total=total_meals,
        ),
    )
