from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import memory


def test_memory_history_list_endpoint(monkeypatch):
    class FakeMemoryService:
        def list_history(self, limit=30):
            return [
                {
                    "id": 1,
                    "city": "北京",
                    "start_date": "2026-05-01",
                    "end_date": "2026-05-02",
                    "planning_mode": "default",
                    "knowledge_vector_store": "milvus",
                    "created_at": "2026-05-01T10:00:00",
                }
            ]

    monkeypatch.setattr(memory, "get_travel_memory_service", lambda: FakeMemoryService())

    app = FastAPI()
    app.include_router(memory.router, prefix="/api")
    client = TestClient(app)

    response = client.get("/api/trip/history")

    assert response.status_code == 200
    assert response.json()["items"][0]["city"] == "北京"


def test_trip_memory_endpoint(monkeypatch):
    class FakeMemoryService:
        def get_city_memory(self, city=None):
            return {
                "city": city,
                "attractions": [{"city": city, "name": "故宫博物院", "visit_count": 1}],
                "summary": "北京历史去过景点: 故宫博物院",
            }

    monkeypatch.setattr(memory, "get_travel_memory_service", lambda: FakeMemoryService())

    app = FastAPI()
    app.include_router(memory.router, prefix="/api")
    client = TestClient(app)

    response = client.get("/api/trip/memory", params={"city": "北京"})

    assert response.status_code == 200
    assert response.json()["attractions"][0]["name"] == "故宫博物院"
