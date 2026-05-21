import json

from app.agents.tools import get_poi_detail
from app.services import amap_service


def test_get_poi_detail_rejects_fake_poi_id():
    if hasattr(get_poi_detail, "invoke"):
        result = get_poi_detail.invoke({"poi_id": "B0001"})
    else:
        result = get_poi_detail(poi_id="B0001")
    data = json.loads(result)

    assert data["success"] is False
    assert data["detail"] == {}
    assert "占位值" in data["error"]


def test_get_poi_detail_rejects_blank_poi_id_without_service_call(monkeypatch):
    called = False

    def fake_get_amap_service():
        nonlocal called
        called = True
        raise AssertionError("get_amap_service should not be called for blank poi_id")

    monkeypatch.setattr(amap_service, "get_amap_service", fake_get_amap_service)

    if hasattr(get_poi_detail, "invoke"):
        result = get_poi_detail.invoke({"poi_id": "   "})
    else:
        result = get_poi_detail(poi_id="   ")
    data = json.loads(result)

    assert called is False
    assert data["success"] is False
    assert data["detail"] == {}
    assert "poi_id为空" in data["error"]
