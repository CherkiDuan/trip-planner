import json
import threading
import time
import types
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError

from app.agents.tools import get_poi_detail, plan_route_between_addresses, search_attractions
from app.services import amap_service
from app.services.amap_service import AmapService, AmapServiceError, _result_error


def _reset_amap_singletons():
    amap_service._amap_mcp_tool = None
    amap_service._amap_service = None
    amap_service._last_amap_call_at = 0.0


def _make_service_with_poi_results(*results):
    class FakeMCPTool:
        def __init__(self, raw_results):
            self.raw_results = list(raw_results)
            self.calls = 0

        def run(self, _request):
            self.calls += 1
            if len(self.raw_results) > 1:
                return self.raw_results.pop(0)
            return self.raw_results[0]

    service = AmapService.__new__(AmapService)
    service.mcp_tool = FakeMCPTool(results)
    service._cache_lock = threading.Lock()
    service._poi_cache = {}
    service._weather_cache = {}
    service._geocode_cache = {}
    return service


def _poi_payload(name="故宫博物院"):
    return {
        "id": "poi-1",
        "name": name,
        "type": "风景名胜",
        "address": "景山前街4号",
        "location": "116.397026,39.918058",
    }


def test_concurrent_get_amap_service_initializes_mcp_once(monkeypatch):
    _reset_amap_singletons()
    created = 0

    class FakePersistentMCPCaller:
        def __init__(self, **_kwargs):
            nonlocal created
            time.sleep(0.05)
            created += 1
            self._available_tools = [{"name": "maps_text_search"}]

        def close(self):
            pass

    monkeypatch.setattr(amap_service, "PersistentMCPCaller", FakePersistentMCPCaller)
    monkeypatch.setattr(amap_service, "get_settings", lambda: types.SimpleNamespace(amap_api_key="test-key"))

    with ThreadPoolExecutor(max_workers=8) as executor:
        services = list(executor.map(lambda _i: amap_service.get_amap_service(), range(8)))

    assert created == 1
    assert len({id(service) for service in services}) == 1
    assert len({id(service.mcp_tool) for service in services}) == 1


def test_search_poi_uses_cache(monkeypatch):
    _reset_amap_singletons()

    class FakeMCPTool:
        def __init__(self):
            self.calls = 0

        def run(self, _request):
            self.calls += 1
            return json.dumps({
                "pois": [{
                    "id": "poi-1",
                    "name": "天安门广场",
                    "type": "风景名胜",
                    "address": "东长安街",
                    "location": "116.397128,39.916527",
                }]
            }, ensure_ascii=False)

    service = AmapService.__new__(AmapService)
    service.mcp_tool = FakeMCPTool()
    service._cache_lock = threading.Lock()
    service._poi_cache = {}
    service._weather_cache = {}
    service._geocode_cache = {}

    first = service.search_poi("天安门", "北京")
    second = service.search_poi("天安门", "北京")

    assert service.mcp_tool.calls == 1
    assert first == second
    assert first[0].name == "天安门广场"


def test_search_poi_parses_content_text_wrapper():
    inner = json.dumps({"pois": [_poi_payload()]}, ensure_ascii=False)
    raw = json.dumps({"content": [{"type": "text", "text": inner}]}, ensure_ascii=False)
    service = _make_service_with_poi_results(raw)

    pois = service.search_poi("故宫", "北京")

    assert service.mcp_tool.calls == 1
    assert len(pois) == 1
    assert pois[0].name == "故宫博物院"


def test_search_poi_parses_textcontent_string_wrapper():
    inner = json.dumps({"pois": [_poi_payload()]}, ensure_ascii=False)
    raw = f"工具 'maps_text_search' 执行结果:\n[TextContent(type='text', text='{inner}', annotations=None)]"
    service = _make_service_with_poi_results(raw)

    pois = service.search_poi("故宫", "北京")

    assert service.mcp_tool.calls == 1
    assert len(pois) == 1
    assert pois[0].name == "故宫博物院"


def test_search_poi_parses_common_amap_location_formats():
    payloads = [
        {**_poi_payload("字符串坐标"), "location": "116.397026,39.918058"},
        {**_poi_payload("空格坐标"), "location": "116.397026 39.918058"},
        {**_poi_payload("字典坐标"), "location": {"lng": "116.397026", "lat": "39.918058"}},
        {**_poi_payload("数组坐标"), "location": ["116.397026", "39.918058"]},
        {**_poi_payload("顶层坐标"), "location": "", "lng": "116.397026", "lat": "39.918058"},
        {**_poi_payload("经纬度全称"), "location": "", "longitude": "116.397026", "latitude": "39.918058"},
        {**_poi_payload("loc字段"), "location": "", "loc": "116.397026,39.918058"},
    ]

    for payload in payloads:
        raw = json.dumps({"pois": [payload]}, ensure_ascii=False)
        service = _make_service_with_poi_results(raw)

        pois = service.search_poi("故宫", "北京")

        assert len(pois) == 1
        assert pois[0].location.longitude == 116.397026
        assert pois[0].location.latitude == 39.918058


def test_search_poi_keeps_poi_with_missing_non_critical_fields():
    raw = json.dumps({
        "pois": [{
            "id": "poi-core",
            "name": "只带核心字段的景点",
            "location": "116.397026,39.918058",
            "tel": [],
        }]
    }, ensure_ascii=False)
    service = _make_service_with_poi_results(raw)

    pois = service.search_poi("景点", "北京")

    assert len(pois) == 1
    assert pois[0].id == "poi-core"
    assert pois[0].name == "只带核心字段的景点"
    assert pois[0].type == ""
    assert pois[0].address == ""
    assert pois[0].tel is None


def test_search_poi_keeps_poi_without_location_when_basic_fields_exist():
    raw = json.dumps({
        "pois": [{
            "id": "B0001",
            "name": "无坐标景点",
            "address": "北京市东城区",
            "typecode": "110000",
        }]
    }, ensure_ascii=False)
    service = _make_service_with_poi_results(raw)

    pois = service.search_poi("景点", "北京")

    assert len(pois) == 1
    assert pois[0].id == "B0001"
    assert pois[0].name == "无坐标景点"
    assert pois[0].address == "北京市东城区"
    assert pois[0].type == "110000"
    assert pois[0].location is None


def test_search_poi_does_not_cache_suspicious_empty_parse():
    suspicious_raw = "工具 'maps_text_search' 执行结果:\n[TextContent(type='text', text='pois returned but not json', annotations=None)]"
    valid_raw = json.dumps({"pois": [_poi_payload("天坛公园")]}, ensure_ascii=False)
    service = _make_service_with_poi_results(suspicious_raw, valid_raw)

    first = service.search_poi("天坛", "北京")
    second = service.search_poi("天坛", "北京")

    assert first == []
    assert service.mcp_tool.calls == 2
    assert len(second) == 1
    assert second[0].name == "天坛公园"


def test_search_poi_caches_normal_empty_result():
    raw = json.dumps({"pois": []}, ensure_ascii=False)
    service = _make_service_with_poi_results(raw)

    first = service.search_poi("不存在的景点", "北京")
    second = service.search_poi("不存在的景点", "北京")

    assert first == []
    assert second == []
    assert service.mcp_tool.calls == 1


def test_text_mcp_error_is_detected():
    error = _result_error(
        "异步操作失败: Error executing tool maps_direction_transit_integrated_by_address: "
        "2 validation errors for maps_direction_transit_integrated_by_addressArguments origin_city Field required",
        {},
    )

    assert error is not None
    assert "Field required" in error


def test_transit_route_infers_city_and_rejects_empty_route():
    class FakeMCPTool:
        def __init__(self):
            self.arguments = None

        def run_tool(self, _tool_name, arguments):
            self.arguments = arguments
            return json.dumps({
                "route": {
                    "paths": [{
                        "distance": "1200",
                        "duration": "600",
                        "steps": [{"instruction": "乘坐地铁前往"}],
                    }]
                }
            }, ensure_ascii=False)

    service = AmapService.__new__(AmapService)
    service.mcp_tool = FakeMCPTool()
    service._cache_lock = threading.Lock()
    service._poi_cache = {}
    service._weather_cache = {}
    service._geocode_cache = {}

    route = service.plan_route("北京站", "故宫", route_type="transit")

    assert service.mcp_tool.arguments["origin_city"] == "北京"
    assert service.mcp_tool.arguments["destination_city"] == "北京"
    assert route["distance"] == 1200.0
    assert route["duration"] == 600


def test_plan_route_tool_fills_transit_city(monkeypatch):
    captured = {}

    class FakeService:
        def plan_route(self, **kwargs):
            captured.update(kwargs)
            return {"distance": 1000, "duration": 600, "route_type": "transit", "description": "地铁"}

    monkeypatch.setattr(amap_service, "get_amap_service", lambda: FakeService())

    if hasattr(plan_route_between_addresses, "invoke"):
        result = plan_route_between_addresses.invoke({
            "origin_address": "北京站",
            "destination_address": "故宫",
            "route_type": "transit",
            "city": "北京",
        })
    else:
        result = plan_route_between_addresses(
            origin_address="北京站",
            destination_address="故宫",
            route_type="transit",
            city="北京",
        )

    data = json.loads(result)
    assert data["success"] is True
    assert captured["origin_city"] == "北京"
    assert captured["destination_city"] == "北京"


def test_plan_route_tool_returns_structured_failure_on_timeout(monkeypatch):
    class FakeService:
        def plan_route(self, **_kwargs):
            raise AmapServiceError("高德 MCP 工具调用超时: maps_direction_transit_integrated_by_address 超过 30 秒未返回")

    monkeypatch.setattr(amap_service, "get_amap_service", lambda: FakeService())

    if hasattr(plan_route_between_addresses, "invoke"):
        result = plan_route_between_addresses.invoke({
            "origin_address": "A",
            "destination_address": "B",
            "route_type": "transit",
            "city": "Beijing",
        })
    else:
        result = plan_route_between_addresses(
            origin_address="A",
            destination_address="B",
            route_type="transit",
            city="Beijing",
        )

    data = json.loads(result)
    assert data["success"] is False
    assert data["route"] is None
    assert "超时" in data["error"]


def test_mcp_timeout_releases_call_lock_for_later_calls():
    class FakeMCPTool:
        def __init__(self):
            self.calls = []

        def run_tool(self, tool_name, arguments):
            self.calls.append(tool_name)
            if tool_name == "maps_direction_transit_integrated_by_address":
                raise FutureTimeoutError()
            return json.dumps({
                "pois": [{
                    "id": "poi-1",
                    "name": "A",
                    "type": "test",
                    "address": "addr",
                    "location": "116.397128,39.916527",
                }]
            }, ensure_ascii=False)

    amap_service._last_amap_call_at = 0.0
    service = AmapService.__new__(AmapService)
    service.mcp_tool = FakeMCPTool()
    service._cache_lock = threading.Lock()
    service._poi_cache = {}
    service._weather_cache = {}
    service._geocode_cache = {}

    try:
        service.plan_route(
            "A",
            "B",
            origin_city="Beijing",
            destination_city="Beijing",
            route_type="transit",
        )
    except AmapServiceError as exc:
        assert "超时" in str(exc)
    else:
        raise AssertionError("Expected timeout to be converted into AmapServiceError")

    pois = service.search_poi("A", "Beijing")

    assert pois[0].name == "A"
    assert service.mcp_tool.calls == [
        "maps_direction_transit_integrated_by_address",
        "maps_text_search",
    ]


def test_search_attractions_returns_structured_error(monkeypatch):
    class FakeService:
        def search_poi(self, **_kwargs):
            raise AmapServiceError("高德地图查询失败: Text Search failed: CUQPS_HAS_EXCEEDED_THE_LIMIT")

    monkeypatch.setattr(amap_service, "get_amap_service", lambda: FakeService())

    if hasattr(search_attractions, "invoke"):
        result = search_attractions.invoke({"city": "北京", "keywords": "天坛"})
    else:
        result = search_attractions(city="北京", keywords="天坛")

    data = json.loads(result)
    assert data["success"] is False
    assert data["city"] == "北京"
    assert data["keywords"] == "天坛"
    assert "CUQPS_HAS_EXCEEDED_THE_LIMIT" in data["error"]
    assert data["items"] == []


def test_get_poi_detail_no_poi_found_is_structured_failure(monkeypatch):
    class FakeService:
        def get_poi_detail(self, **_kwargs):
            raise AmapServiceError("高德POI详情查询失败: No POI found")

    monkeypatch.setattr(amap_service, "get_amap_service", lambda: FakeService())

    if hasattr(get_poi_detail, "invoke"):
        result = get_poi_detail.invoke({"poi_id": "B000A8UIN8"})
    else:
        result = get_poi_detail(poi_id="B000A8UIN8")

    data = json.loads(result)
    assert data["success"] is False
    assert "No POI found" in data["error"]
    assert data["detail"] == {}


def test_close_amap_service_closes_persistent_caller():
    class FakeTool:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    fake_tool = FakeTool()
    amap_service._amap_service = types.SimpleNamespace(mcp_tool=fake_tool)
    amap_service._amap_mcp_tool = fake_tool

    amap_service.close_amap_service()

    assert fake_tool.closed is True
    assert amap_service._amap_service is None
    assert amap_service._amap_mcp_tool is None
