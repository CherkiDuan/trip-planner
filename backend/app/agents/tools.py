"""LangChain 旅行规划工具。
定义 Agent 能调用的所有 LangChain tools。"""

import json
import re
from typing import Any, Optional

try:
    from langchain_core.tools import tool
except Exception:
    def tool(*_args, **_kwargs):
        def decorator(func):
            func.name = func.__name__
            func.description = _kwargs.get("description", "")
            return func
        return decorator

from ..rag.rag_service import get_current_rag_provider, get_travel_rag_service
from ..utils.logger import logger


def _json(data: Any) -> str:
    """把工具结果序列化成模型易读的 JSON 字符串。"""
    return json.dumps(data, ensure_ascii=False, default=str)


def _dump_model_list(items: list[Any]) -> list[dict[str, Any]]:
    """把 Pydantic 模型或普通对象列表转换成可 JSON 化的 dict 列表。
       得先把列表内容转成字典，才能调用 _json 函数把字典转成Json"""
    # 工具返回给模型前统一转成普通 dict，避免 Pydantic 对象直接进入 ToolMessage。
    dumped = []
    for item in items:
        if hasattr(item, "model_dump"):
            dumped.append(item.model_dump())
        elif isinstance(item, dict):
            dumped.append(item)
        else:
            dumped.append({"raw": str(item)})
    return dumped


def _is_fake_poi_id(poi_id: str) -> bool:
    """判断 poi_id 是否像模型编造的占位 ID。"""
    return bool(re.fullmatch(r"B0{3,}\d+", (poi_id or "").strip()))


def _is_blank_poi_id(poi_id: str) -> bool:
    """判断 poi_id 是否为空或全空白。"""
    return not (poi_id or "").strip()


@tool(description="搜索指定城市的景点或兴趣点。入参: city 城市名, keywords 搜索关键词, citylimit 是否限制城市。")
def search_attractions(city: str, keywords: str = "景点", citylimit: bool = True) -> str:
    """给 Agent 使用的景点/兴趣点搜索工具。"""
    # 景点搜索是 planner 最常用的地图工具，返回结构固定为 success/city/keywords/items。
    try:
        from ..services.amap_service import get_amap_service

        pois = get_amap_service().search_poi(keywords=keywords, city=city, citylimit=citylimit)
        return _json({"success": True, "city": city, "keywords": keywords, "items": _dump_model_list(pois)})
    except Exception as exc:
        logger.error(f"[tool search_attractions]失败: {exc}")
        return _json({"success": False, "city": city, "keywords": keywords, "error": str(exc), "items": []})


@tool(description="搜索指定城市的酒店。入参: city 城市名, accommodation 住宿偏好。")
def search_hotels(city: str, accommodation: str = "酒店") -> str:
    """给 Agent 使用的酒店搜索工具，会把住宿偏好转换成高德搜索关键词。"""
    # accommodation 可能是“经济型/民宿”等偏好，这里转成适合高德文本搜索的关键词。
    try:
        from ..services.amap_service import get_amap_service

        keywords = accommodation if "酒店" in accommodation or "民宿" in accommodation else f"{accommodation}酒店"
        pois = get_amap_service().search_poi(keywords=keywords, city=city, citylimit=True)
        return _json({"success": True, "city": city, "keywords": keywords, "items": _dump_model_list(pois)})
    except Exception as exc:
        logger.error(f"[tool search_hotels]失败: {exc}")
        return _json({"success": False, "city": city, "keywords": accommodation, "error": str(exc), "items": []})


@tool(description="查询城市天气。入参: city 城市名。")
def get_city_weather(city: str) -> str:
    """给 Agent 使用的城市天气查询工具。"""
    # 天气工具只包一层结构化 JSON，具体解析和缓存都交给 AmapService。
    try:
        from ..services.amap_service import get_amap_service

        weather = get_amap_service().get_weather(city=city)
        return _json({"success": True, "city": city, "items": _dump_model_list(weather)})
    except Exception as exc:
        logger.error(f"[tool get_city_weather]失败: {exc}")
        return _json({"success": False, "city": city, "error": str(exc), "items": []})


@tool(description="规划两点之间路线。入参: origin_address 起点, destination_address 终点, route_type walking/driving/transit, city 城市名。公共交通 transit 必须提供 city 或 origin_city/destination_city。")
def plan_route_between_addresses(
    origin_address: str,
    destination_address: str,
    route_type: str = "walking",
    city: Optional[str] = None,
    origin_city: Optional[str] = None,
    destination_city: Optional[str] = None,
) -> str:
    """给 Agent 使用的路线规划工具，统一封装步行、驾车和公交路线。"""
    try:
        from ..services.amap_service import get_amap_service

        route = get_amap_service().plan_route(
            origin_address=origin_address,
            destination_address=destination_address,
            origin_city=origin_city or city,
            destination_city=destination_city or city,
            route_type=route_type,
        )
        return _json({"success": True, "route": route})
    except Exception as exc:
        logger.error(f"[tool plan_route_between_addresses]失败: {exc}")
        return _json({"success": False, "error": str(exc), "route": None})


@tool(description="根据高德 POI ID 获取地点详情。入参: poi_id。")
def get_poi_detail(poi_id: str) -> str:
    """给 Agent 使用的 POI 详情工具，按高德 poi_id 查询地点详情。"""
    # 空 ID 或明显占位 ID 会造成无意义的详情请求，所以在工具入口先短路。
    if _is_blank_poi_id(poi_id):
        return _json({
            "success": False,
            "error": "poi_id为空,已跳过详情查询",
            "detail": {},
        })

    if _is_fake_poi_id(poi_id):
        return _json({
            "success": False,
            "error": "poi_id疑似模型占位值,已拒绝调用详情工具",
            "detail": {},
        })

    try:
        from ..services.amap_service import get_amap_service

        detail = get_amap_service().get_poi_detail(poi_id=poi_id)
        return _json({"success": True, "detail": detail})
    except Exception as exc:
        log_message = f"[tool get_poi_detail]失败: {exc}"
        if "No POI found" in str(exc):
            logger.warning(log_message)
        else:
            logger.error(log_message)
        return _json({"success": False, "error": str(exc), "detail": {}})


@tool(description="根据景点名称搜索图片 URL。入参: name 景点名称。")
def search_attraction_photo(name: str) -> str:
    """给 Agent 使用的景点图片搜索工具，返回单张图片 URL。"""
    try:
        from ..services.unsplash_service import get_unsplash_service

        photo_url = get_unsplash_service().get_photo_url(f"{name} China landmark")
        if not photo_url:
            photo_url = get_unsplash_service().get_photo_url(name)
        return _json({"success": True, "name": name, "photo_url": photo_url})
    except Exception as exc:
        logger.error(f"[tool search_attraction_photo]失败: {exc}")
        return _json({"success": False, "message": str(exc), "photo_url": None})


@tool(description="检索旅行知识库,为旅行规划补充通用规则、季节建议、预算建议和安全提示。入参: query。")
def travel_knowledge_search(query: str) -> str:
    """给 Agent 使用的 RAG 知识库检索工具。"""
    # 问题：这个query是由什么得到的？是模型自己根据用户输入进行总结得出的吗？
    # 答：这个query不是我们后端提前手写传进去的，也不是 PlanningContextBuilder 构建的最终 user context。
    # 它是 LangChain Agent 在运行过程中，由模型自己决定调用工具时生成的工具入参。
    # 问题：模型运行时的用户消息（上下午）中不是已经有rag section了吗，但我们是模型运行过程中才使用rag工具，那之前上下文中是没注入rag内容吗？
    # 答：是的，RAG 内容不是初始 context section 的一部分，而是在 Agent tool calling 过程中作为工具消息加入上下文窗口的。
    # 我们上下文中没有rag section，只有 Evidence section，这部分会注入一句话“请调用 travel_knowledge_search 工具获取知识”。
    try:
        return get_travel_rag_service(get_current_rag_provider()).search(query)
    except Exception as exc:
        logger.error(f"[tool travel_knowledge_search]失败: {exc}")
        return "暂无可用旅行知识参考"


def get_trip_planning_tools():
    """获取旅行规划 Agent 可调用的全部工具列表。"""
    # 这里决定 LangChain Agent 能看到哪些工具；新增/删除工具会直接影响 tool calling。
    return [
        search_attractions,
        search_hotels,
        get_city_weather,
        plan_route_between_addresses,
        get_poi_detail,
        search_attraction_photo,
        travel_knowledge_search,
    ]
