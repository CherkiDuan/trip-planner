"""高德地图MCP服务封装
把“高德地图 MCP 工具”封装成一个 Python 服务类，供项目中的 API 路由和业务逻辑统一调用。
封装高德地图 MCP，提供 POI、天气、路线、详情能力。

你可以把它理解成一个“地图服务适配层”：
底层：amap-mcp-server 这种 MCP 工具服务
中间层：这个文件里的 AmapService
上层：map.py、poi.py 这些 API 路由文件
"""

import ast
import json
import os
import re
import threading
import time
import asyncio
from concurrent.futures import TimeoutError as FutureTimeoutError
from typing import List, Dict, Any, Optional
from ..config import get_settings
from ..models.schemas import Location, POIInfo, WeatherInfo, RouteInfo
from ..utils.logger import logger

# 全局MCP工具实例，用来保存高德地图 MCP 工具实例
_amap_mcp_tool = None
_amap_mcp_tool_lock = threading.Lock()

_amap_service = None
_amap_service_lock = threading.Lock()

_amap_call_lock = threading.Lock()
_last_amap_call_at = 0.0
_AMAP_MIN_CALL_INTERVAL = 0.4
_AMAP_TOOL_TIMEOUT_SECONDS = float(os.getenv("AMAP_TOOL_TIMEOUT", "30"))
_ERROR_TEXT_MARKERS = (
    "异步操作失败",
    "MCP 操作失败",
    "validation errors",
    "Field required",
    "错误",
    "失败",
)
_COMMON_CITY_NAMES = (
    "北京", "上海", "天津", "重庆", "广州", "深圳", "杭州", "南京", "苏州", "成都",
    "武汉", "西安", "长沙", "郑州", "青岛", "厦门", "福州", "昆明", "大连", "沈阳",
)


class AmapServiceError(RuntimeError):
    """高德 MCP 服务调用失败。"""


class PersistentMCPCaller:
    """在后台事件循环中持有一个长期 MCPClient 连接。

    AMap MCP 是异步 stdio 工具，本类把它封装成同步可调用对象，
    供 FastAPI service 和 LangChain tools 在普通同步函数里复用。
    """

    def __init__(self, server_command: List[str], env: Dict[str, str]):
        """启动后台事件循环，并建立 MCPClient 连接。"""
        self.server_command = server_command
        self.env = env
        self._available_tools: list[dict[str, Any]] = []
        self._client = None
        self._closed = False
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, name="amap-mcp-client", daemon=True)
        self._thread.start()
        try:
            self._run_coroutine(self._connect())
        except Exception:
            self._closed = True
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=10)
            raise

    def _run_loop(self) -> None:
        """后台线程入口：运行 MCP 专用 asyncio event loop。"""
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()
        self._loop.close()

    def _run_coroutine(self, coro, timeout: Optional[float] = None, operation: str = "MCP operation"):
        """在后台 loop 中执行协程，并以同步方式等待结果。"""
        # MCPClient 运行在后台 asyncio loop 中，同步业务代码通过 future 等待结果。
        if self._closed:
            raise RuntimeError("高德 MCP 连接已关闭")
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        timeout = timeout or _AMAP_TOOL_TIMEOUT_SECONDS
        try:
            return future.result(timeout=timeout)
        except FutureTimeoutError:
            future.cancel()
            logger.error(f"[amap mcp]调用超时: operation={operation}, timeout={timeout}s")
            raise

    async def _connect(self) -> None:
        """创建 MCPClient，并读取可用工具列表。"""
        # 连接只初始化一次，后续工具调用复用同一个 MCP stdio 子进程。
        if self._client is not None:
            return
        try:
            from hello_agents.protocols.mcp.client import MCPClient
        except ImportError as exc:
            raise RuntimeError("hello-agents未安装,无法初始化高德MCP工具") from exc

        client = MCPClient(self.server_command, env=self.env)
        await client.__aenter__()
        self._client = client
        self._available_tools = await client.list_tools()

    async def _call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> str:
        """调用一个 MCP 工具，并把结果包装成统一文本格式。"""
        # 统一包一层“工具执行结果”文本，后面的解析函数会兼容这种包装格式。
        if self._client is None:
            await self._connect()
        result = await self._client.call_tool(tool_name, arguments)
        return f"工具 '{tool_name}' 执行结果:\n{result}"

    async def _close(self) -> None:
        """关闭 MCPClient 上下文。"""
        if self._client is not None:
            await self._client.__aexit__(None, None, None)
            self._client = None

    def run_tool(self, tool_name: str, arguments: Dict[str, Any]) -> str:
        """同步调用指定 MCP 工具。"""
        operation = f"{tool_name} args={_preview(arguments, 300)}"
        return self._run_coroutine(
            self._call_tool(tool_name, arguments),
            timeout=_AMAP_TOOL_TIMEOUT_SECONDS,
            operation=operation,
        )

    def run(self, parameters: Dict[str, Any]) -> str:
        """兼容原 MCPTool.run 的调用形状,便于测试和局部复用。"""
        action = parameters.get("action", "").lower()
        if action == "list_tools":
            return json.dumps(self._available_tools, ensure_ascii=False)
        if action == "call_tool" or parameters.get("tool_name"):
            return self.run_tool(parameters["tool_name"], parameters.get("arguments", {}))
        return "错误：必须指定 action 参数或 tool_name 参数"

    def close(self) -> None:
        """关闭后台 MCP 连接和事件循环。"""
        if self._closed:
            return
        try:
            future = asyncio.run_coroutine_threadsafe(self._close(), self._loop)
            future.result(timeout=10)
        finally:
            self._closed = True
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=10)


_KNOWN_LIST_KEYS = (
    "pois",
    "poi",
    "results",
    "data",
    "casts",
    "forecast",
    "forecasts",
    "lives",
    "live",
    "paths",
    "path",
    "transits",
    "geocodes",
)
_TEXT_CONTENT_RE = re.compile(
    r"text=(?P<quote>['\"])(?P<text>(?:\\.|(?!(?P=quote)).)*)(?P=quote)",
    re.DOTALL,
)
_PARSE_MARKERS = (
    "TextContent",
    '"content"',
    "'content'",
    '"pois"',
    "'pois'",
    '"results"',
    "'results'",
    '"data"',
    "'data'",
)


def _loads_json(value: str) -> Any:
    """尝试把字符串解析成 JSON，失败时返回 None。"""
    try:
        return json.loads(value)
    except Exception:
        return None


def _decode_text_content(match: re.Match[str]) -> str:
    """解码 TextContent(...) 字符串里的 text='...' 内容。"""
    quote = match.group("quote")
    text = match.group("text")
    try:
        return ast.literal_eval(f"{quote}{text}{quote}")
    except Exception:
        return text


def _iter_embedded_json(text: str):
    """从一段普通文本中依次扫描可能嵌入的 JSON 对象或数组。"""
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char not in "{[":
            continue
        try:
            value, _end = decoder.raw_decode(text[index:])
        except Exception:
            continue
        yield value


def _contains_list_key(payload: Any, *keys: str) -> bool:
    """递归判断 payload 中是否存在指定名称的业务列表。"""
    if isinstance(payload, dict):
        for key in keys:
            if isinstance(payload.get(key), list):
                return True
        return any(_contains_list_key(value, *keys) for value in payload.values())
    if isinstance(payload, list):
        return any(_contains_list_key(item, *keys) for item in payload)
    return False


def _looks_like_text_wrapper(value: Any) -> bool:
    """判断某个对象是否像 MCP content/text 包装，而不是业务数据本身。"""
    if isinstance(value, dict):
        return "text" in value and ("type" in value or len(value) <= 3)
    if isinstance(value, str):
        return "TextContent" in value or "text=" in value
    return False


def _is_wrapper_list(value: list[Any]) -> bool:
    """判断列表是否整体都是 MCP 文本包装项。"""
    return bool(value) and all(_looks_like_text_wrapper(item) for item in value)


def _unwrap_mcp_payload(payload: Any, depth: int = 0) -> Any:
    """拆开 MCP content/text/TextContent 包装，尽量返回内部业务 JSON。"""
    # MCP 返回经常有 content/text/TextContent 多层包装，这里递归拆到真正业务 JSON。
    if depth > 5:
        return payload

    if isinstance(payload, dict):
        text_value = payload.get("text")
        if isinstance(text_value, str):
            inner = _extract_json_payload(text_value, depth + 1)
            if inner not in ({}, []):
                return inner

        content = payload.get("content")
        if isinstance(content, list):
            for item in content:
                inner = _unwrap_mcp_payload(item, depth + 1)
                if inner is not item and inner not in ({}, []):
                    return inner

        return payload

    if isinstance(payload, list):
        for item in payload:
            inner = _unwrap_mcp_payload(item, depth + 1)
            if inner is not item and inner not in ({}, []):
                return inner
        return payload

    if isinstance(payload, str):
        inner = _extract_json_payload(payload, depth + 1)
        if inner not in ({}, []):
            return inner

    return payload


def _extract_json_payload(result: Any, depth: int = 0) -> Any:
    """从 MCP 返回中提取业务 JSON。

    AMap MCP 可能返回纯 JSON、content 包装、TextContent 字符串或带说明文字的结果，
    本函数负责把这些形态统一拆成后续解析函数可以处理的 dict/list。
    """
    # 优先解析完整 JSON；如果是日志式字符串，再扫描其中嵌入的 JSON 片段。
    if depth > 5:
        return result if isinstance(result, (dict, list)) else {}

    if isinstance(result, (dict, list)):
        return _unwrap_mcp_payload(result, depth)

    if not isinstance(result, str):
        return {}

    text = result.strip()
    loaded = _loads_json(text)
    if loaded is not None:
        return _unwrap_mcp_payload(loaded, depth)

    for match in _TEXT_CONTENT_RE.finditer(text):
        inner = _extract_json_payload(_decode_text_content(match), depth + 1)
        if inner not in ({}, []):
            return inner

    first_payload = None
    for candidate in _iter_embedded_json(text):
        payload = _unwrap_mcp_payload(candidate, depth)
        if first_payload is None:
            first_payload = payload
        if _contains_list_key(payload, *_KNOWN_LIST_KEYS):
            return payload

    return first_payload if first_payload is not None else {}


def _payload_error(payload: Any) -> Optional[str]:
    """从结构化 payload 中识别高德或 MCP 错误信息。"""
    if not isinstance(payload, dict):
        return None

    error = payload.get("error")
    if error:
        return str(error)

    if str(payload.get("status", "")).strip() == "0":
        info = payload.get("info") or payload.get("infocode") or payload.get("message")
        return str(info or "高德地图接口返回失败状态")

    return None


def _result_error(result: Any, payload: Any) -> Optional[str]:
    """综合检查结构化 payload 和原始文本中是否包含错误。"""
    error = _payload_error(payload)
    if error:
        return error

    if isinstance(result, str):
        for marker in _ERROR_TEXT_MARKERS:
            if marker in result:
                return result[:500]

    return None


def _infer_city_from_address(*addresses: Optional[str]) -> Optional[str]:
    """从地址文本中粗略识别城市。

    公共交通路线工具通常要求 origin_city/destination_city，
    当前端或 Agent 没传时会用它从地址里猜一个城市。
    """
    text = " ".join(address for address in addresses if address)
    if not text:
        return None

    city_match = re.search(r"([\u4e00-\u9fa5]{2,10}市)", text)
    if city_match:
        return city_match.group(1).removesuffix("市")

    for city in _COMMON_CITY_NAMES:
        if city in text:
            return city

    return None


def _preview(result: Any, length: int = 200) -> str:
    """生成安全的日志预览，用于避免打印完整 MCP 原文。"""
    text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
    return text[:length]


def _payload_shape(value: Any) -> str:
    """生成 payload 形态摘要，用于判断解析前后的数据结构。"""
    # 只记录返回形态摘要，不把完整高德原文写入日志。
    if isinstance(value, dict):
        keys = ",".join(str(key) for key in list(value.keys())[:5])
        return f"dict(keys={keys})"
    if isinstance(value, list):
        return f"list(len={len(value)})"
    if isinstance(value, str):
        markers = [marker for marker in ("TextContent", "content", "pois", "results", "data") if marker in value]
        marker_text = "+".join(markers) if markers else "none"
        return f"str(len={len(value)},markers={marker_text})"
    return type(value).__name__


def _raw_has_parse_markers(result: Any) -> bool:
    """判断原始返回里是否带有疑似可解析业务数据的标记。"""
    if isinstance(result, str):
        text = result
    else:
        text = json.dumps(result, ensure_ascii=False, default=str)
    return any(marker in text for marker in _PARSE_MARKERS)


def _first_scalar(value: Any) -> Any:
    """从列表/元组中取第一个有效标量值。"""
    if isinstance(value, (list, tuple)):
        for item in value:
            if item not in (None, "", []):
                return item
        return None
    return value


def _stringify_optional(value: Any) -> Optional[str]:
    """把高德返回中的可选字段安全转换成非空字符串。"""
    value = _first_scalar(value)
    if value in (None, "", []):
        return None
    if isinstance(value, (list, tuple)):
        parts = [str(part).strip() for part in value if str(part).strip()]
        return ",".join(parts) if parts else None
    return str(value).strip() or None


def _value_preview(value: Any, length: int = 80) -> str:
    """生成字段值的短预览，供解析日志使用。"""
    if value is None:
        return "missing"
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text[:length]


def _value_shape(value: Any) -> str:
    """描述字段类型和值预览，避免日志打印完整对象。"""
    if value is None:
        return "missing"
    return f"{type(value).__name__}:{_value_preview(value)}"


def _nested_key_summary(item: dict[str, Any], limit: int = 4) -> str:
    """摘要展示 POI 中一层嵌套字段的 key。"""
    nested = []
    for key, value in item.items():
        if isinstance(value, dict):
            nested.append(f"{key}({','.join(str(sub_key) for sub_key in list(value.keys())[:5])})")
        elif isinstance(value, list) and value and isinstance(value[0], dict):
            nested.append(f"{key}[0]({','.join(str(sub_key) for sub_key in list(value[0].keys())[:5])})")
        if len(nested) >= limit:
            break
    return "|".join(nested) if nested else "none"


def _sample_poi_shape(item: Any) -> dict[str, str]:
    """生成单个 POI 的字段结构摘要。

    当 AMap 返回字段结构变化时，这个摘要能帮助判断坐标、id、地址等字段在哪里。
    """
    # 只取第一个 picked POI 的字段形态，用于定位真实 AMap 字段结构。
    if not isinstance(item, dict):
        return {
            "sample_poi_keys": "none",
            "field_presence": "not_dict",
            "location_shape": "missing",
            "lnglat_shape": "missing",
            "nested_keys": "none",
        }

    watched_fields = (
        "location",
        "loc",
        "lng",
        "lat",
        "longitude",
        "latitude",
        "entrance_location",
        "navi_poiid",
        "business_area",
    )
    presence = ",".join(f"{field}={int(field in item)}" for field in watched_fields)
    lnglat = " ".join(
        f"{field}={_value_shape(item.get(field))}"
        for field in ("lng", "lat", "longitude", "latitude")
        if field in item
    )
    return {
        "sample_poi_keys": ",".join(str(key) for key in list(item.keys())[:10]) or "none",
        "field_presence": presence,
        "location_shape": _value_shape(item.get("location")),
        "loc_shape": _value_shape(item.get("loc")),
        "lnglat_shape": lnglat or "missing",
        "nested_keys": _nested_key_summary(item),
    }


def _parse_location(value: Any) -> Optional[Location]:
    """把高德返回的多种坐标形态解析成 Location。"""
    # 兼容字符串、数组和 dict 坐标；解析失败返回 None，不在这里伪造坐标。
    if isinstance(value, Location):
        return value
    if isinstance(value, dict):
        coordinates = value.get("coordinates")
        if isinstance(coordinates, (list, tuple)) and len(coordinates) >= 2:
            lng, lat = coordinates[0], coordinates[1]
        else:
            lng = (
                value.get("longitude")
                or value.get("lng")
                or value.get("lon")
                or value.get("x")
            )
            lat = value.get("latitude") or value.get("lat") or value.get("y")
    elif isinstance(value, (list, tuple)) and len(value) >= 2:
        lng, lat = value[0], value[1]
    elif isinstance(value, str):
        numbers = re.findall(r"-?\d+(?:\.\d+)?", value)
        if len(numbers) < 2:
            return None
        lng, lat = numbers[0], numbers[1]
    else:
        return None

    try:
        return Location(longitude=float(lng), latitude=float(lat))
    except Exception:
        return None


def _parse_location_pair(lng: Any, lat: Any) -> Optional[Location]:
    """把拆开的经度和纬度字段解析成 Location。"""
    if lng in (None, "", []) or lat in (None, "", []):
        return None
    return _parse_location([lng, lat])


def _extract_direct_poi_location(item: dict[str, Any]) -> Optional[Location]:
    """从 POI 顶层字段中提取坐标。"""
    # 先尝试单字段 location/loc，再尝试拆开的 longitude+latitude 或 lng+lat。
    for key in ("location", "loc", "point", "lnglat"):
        location = _parse_location(item.get(key))
        if location:
            return location

    for lng_key, lat_key in (("longitude", "latitude"), ("lng", "lat")):
        location = _parse_location_pair(item.get(lng_key), item.get(lat_key))
        if location:
            return location

    return None


def _extract_poi_location(item: dict[str, Any]) -> Optional[Location]:
    """从单个 POI 中提取坐标。

    先查顶层常见字段，再查 entrance_location、geo、geometry 等一层嵌套字段。
    """
    # POI 坐标可能在一层嵌套字段里，最多只向常见嵌套结构探一层。
    location = _extract_direct_poi_location(item)
    if location:
        return location

    for nested_key in ("entrance_location", "navi_location", "location_info", "geo", "geometry"):
        nested = item.get(nested_key)
        if isinstance(nested, dict):
            location = _extract_direct_poi_location(nested)
            if location:
                return location
        else:
            location = _parse_location(nested)
            if location:
                return location

    return None


def _build_poi_info(
    *,
    poi_id: str,
    name: str,
    poi_type: str,
    address: str,
    location: Optional[Location],
    tel: Optional[str],
) -> POIInfo:
    """把高德 POI 字典中的关键字段整理成项目内部 POIInfo。"""
    # 部分 AMap POI 没有坐标；这里允许保留基本信息，不在 service 层填假坐标。
    data = {
        "id": poi_id,
        "name": name,
        "type": poi_type,
        "address": address,
        "location": location,
        "tel": tel,
    }
    if location is None:
        if hasattr(POIInfo, "model_construct"):
            return POIInfo.model_construct(**data)
        return POIInfo.construct(**data)
    return POIInfo(**data)


def _pick_list(payload: Any, *keys: str) -> list[Any]:
    """从高德/MCP 嵌套返回中提取业务列表。

    例如 POI 搜索提取 pois，天气提取 casts/lives，路线提取 paths/transits。
    """
    # 优先找 pois/results/data 这类业务列表，避免把 MCP content wrapper 当成 POI 列表。
    payload = _unwrap_mcp_payload(payload)

    if isinstance(payload, list):
        for item in payload:
            nested = _pick_list(item, *keys)
            if nested:
                return nested
        if _is_wrapper_list(payload):
            return []
        return payload

    if not isinstance(payload, dict):
        if isinstance(payload, str):
            inner = _extract_json_payload(payload)
            if inner not in ({}, []):
                return _pick_list(inner, *keys)
        return []

    for key in keys:
        value = payload.get(key)
        if isinstance(value, list):
            if _is_wrapper_list(value):
                nested = _pick_list(value, *keys)
                if nested:
                    return nested
                continue
            return value
        if isinstance(value, (dict, str)):
            nested = _pick_list(value, *keys)
            if nested:
                return nested

    for value in payload.values():
        if isinstance(value, (dict, list, str)):
            nested = _pick_list(value, *keys)
            if nested:
                return nested
    return []


def get_amap_mcp_tool():
    """
    获取高德地图MCP工具实例(单例模式)
    
    Returns:
        MCPTool实例
    """
    global _amap_mcp_tool   #函数内部要操作外面的全局变量 _amap_mcp_tool

    if _amap_mcp_tool is None:
        with _amap_mcp_tool_lock:
            if _amap_mcp_tool is None:
                settings = get_settings()

                if not settings.amap_api_key:
                    raise ValueError("高德地图API Key未配置,请在.env文件中设置AMAP_API_KEY")

                # 创建持久 MCP 调用器,避免每次工具调用都重新启动 stdio 子进程
                _amap_mcp_tool = PersistentMCPCaller(
                    server_command=["uvx", "amap-mcp-server"],
                    env={"AMAP_MAPS_API_KEY": settings.amap_api_key},
                )

                print(f"✅ 高德地图MCP工具初始化成功")
                print(f"   工具数量: {len(_amap_mcp_tool._available_tools)}")

                # 打印可用工具列表
                if _amap_mcp_tool._available_tools:
                    print("   可用工具:")
                    for tool in _amap_mcp_tool._available_tools[:5]:  # 只打印前5个
                        print(f"     - {tool.get('name', 'unknown')}")
                    if len(_amap_mcp_tool._available_tools) > 5:
                        print(f"     ... 还有 {len(_amap_mcp_tool._available_tools) - 5} 个工具")

    return _amap_mcp_tool


class AmapService:
    """高德地图服务封装类。

    这是项目地图能力的统一 service：负责调用 AMap MCP、解析返回、
    维护缓存，并向 tools/API 提供 POI、天气、路线、地理编码和详情查询。
    """
    
    def __init__(self):
        """初始化 AMap service，并准备 MCP caller 与本地缓存。"""
        # service 内部维护少量进程级缓存，避免同一请求链路反复打高德 MCP。
        self.mcp_tool = get_amap_mcp_tool() # 获取MCP工具实例并保存到服务类中，供后续方法调用
        self._cache_lock = threading.Lock()
        self._poi_cache: dict[tuple[str, str, bool], List[POIInfo]] = {}
        self._weather_cache: dict[str, List[WeatherInfo]] = {}
        self._geocode_cache: dict[tuple[str, Optional[str]], Optional[Location]] = {}

    def _run_mcp_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Any:
        """统一执行一次高德 MCP 工具调用。

        所有 AMap 能力最终都通过它进入 MCP；它负责串行化、限流、超时日志和错误转换。
        """
        # 高德 MCP stdio 子进程不适合并发乱序调用，这里用锁和最小间隔保护。
        global _last_amap_call_at

        started_at = time.monotonic()
        logger.info(f"[amap mcp]调用开始: tool={tool_name}, args={_preview(arguments, 300)}")
        with _amap_call_lock:
            try:
                elapsed = time.monotonic() - _last_amap_call_at
                if elapsed < _AMAP_MIN_CALL_INTERVAL:
                    time.sleep(_AMAP_MIN_CALL_INTERVAL - elapsed)

                if hasattr(self.mcp_tool, "run_tool"):
                    result = self.mcp_tool.run_tool(tool_name, arguments)
                else:
                    result = self.mcp_tool.run({
                        "action": "call_tool",
                        "tool_name": tool_name,
                        "arguments": arguments
                    })
                _last_amap_call_at = time.monotonic()
                duration = time.monotonic() - started_at
                logger.info(f"[amap mcp]调用成功: tool={tool_name}, elapsed={duration:.2f}s")
                return result
            except FutureTimeoutError as exc:
                duration = time.monotonic() - started_at
                logger.error(
                    f"[amap mcp]调用超时: tool={tool_name}, elapsed={duration:.2f}s, "
                    f"timeout={_AMAP_TOOL_TIMEOUT_SECONDS}s"
                )
                raise AmapServiceError(
                    f"高德 MCP 工具调用超时: {tool_name} 超过 {_AMAP_TOOL_TIMEOUT_SECONDS:g} 秒未返回"
                ) from exc
            except Exception as exc:
                duration = time.monotonic() - started_at
                logger.error(f"[amap mcp]调用失败: tool={tool_name}, elapsed={duration:.2f}s, error={exc}")
                raise
    
    def search_poi(self, keywords: str, city: str, citylimit: bool = True) -> List[POIInfo]:
        """
        搜索 POI 并转换成项目内部 POIInfo 列表。

        这是 search_attractions/search_hotels 和地图 API 共用的核心函数，
        负责调用 maps_text_search、解包 MCP 返回、提取 pois、解析字段并缓存结果。
        
        Args:
            keywords: 搜索关键词
            city: 城市
            citylimit: 是否限制在城市范围内
            
        Returns:
            POI信息列表
        """
        # POI 搜索是 Agent 最常用的地图工具，因此先查缓存，再调用 MCP。
        cache_key = (city, keywords, citylimit)
        with self._cache_lock:
            if cache_key in self._poi_cache:
                cached = self._poi_cache[cache_key]
                logger.info(
                    "[amap poi] event=cache_hit city={} keywords={} citylimit={} cached_count={}",
                    city,
                    keywords,
                    citylimit,
                    len(cached),
                )
                return cached

        logger.info(
            "[amap poi] event=cache_miss city={} keywords={} citylimit={}",
            city,
            keywords,
            citylimit,
        )

        try:
            # 调用MCP工具（调用 MCP 服务中的 maps_text_search 工具。）
            result = self._run_mcp_tool("maps_text_search", {
                "keywords": keywords,
                "city": city,
                "citylimit": str(citylimit).lower()
            })
            
            # MCP 工具可能返回纯 JSON,也可能返回 content/text 包装。
            payload = _extract_json_payload(result)
            error = _result_error(result, payload)
            if error:
                raise AmapServiceError(f"高德地图查询失败: {error}")

            poi_items = _pick_list(payload, "pois", "poi", "results", "data")
            has_business_list = _contains_list_key(payload, "pois", "poi", "results", "data")
            if poi_items:
                # 只记录第一条 POI 的字段形态，用于排查 AMap 返回结构变化。
                sample_shape = _sample_poi_shape(poi_items[0])
                logger.info(
                    "[amap poi] event=sample_shape city={} keywords={} sample_poi_keys={} "
                    "field_presence={} location_shape={} loc_shape={} lnglat_shape={} nested_keys={}",
                    city,
                    keywords,
                    sample_shape["sample_poi_keys"],
                    sample_shape["field_presence"],
                    sample_shape["location_shape"],
                    sample_shape["loc_shape"],
                    sample_shape["lnglat_shape"],
                    sample_shape["nested_keys"],
                )

            parsed = []
            skipped_non_dict = 0
            skipped_missing_name = 0
            skipped_missing_identity = 0
            location_parse_failed = 0
            kept_without_location = 0
            first_poi_keys = ""
            for item in poi_items:
                # 保留条件尽量宽松：有名称，并且有地址或 id，即可返回给上层工具。
                if not isinstance(item, dict):
                    skipped_non_dict += 1
                    continue
                if not first_poi_keys:
                    first_poi_keys = ",".join(str(key) for key in list(item.keys())[:8])

                name = _stringify_optional(item.get("name") or item.get("title"))
                if not name:
                    skipped_missing_name += 1
                    continue

                poi_id = _stringify_optional(item.get("id") or item.get("poiid")) or ""
                address = _stringify_optional(item.get("address") or item.get("adname") or item.get("cityname")) or ""
                if not poi_id and not address:
                    skipped_missing_identity += 1
                    continue

                location = _extract_poi_location(item)
                if not location:
                    # 无坐标 POI 仍保留，后续 planner/normalize 再决定是否需要城市中心兜底。
                    location_parse_failed += 1
                    kept_without_location += 1

                parsed.append(
                    _build_poi_info(
                        poi_id=poi_id,
                        name=name,
                        poi_type=_stringify_optional(item.get("type") or item.get("category") or item.get("typecode")) or "",
                        address=address,
                        location=location,
                        tel=_stringify_optional(item.get("tel")),
                    )
                )

            suspected_parse_failed = (
                not parsed
                and not has_business_list
                and _raw_has_parse_markers(result)
            )
            logger.info(
                "[amap poi] event=parse_result city={} keywords={} raw_shape={} payload_shape={} "
                "picked_count={} parsed_count={} kept_without_location={} location_parse_failed={} suspected_parse_failed={}",
                city,
                keywords,
                _payload_shape(result),
                _payload_shape(payload),
                len(poi_items),
                len(parsed),
                kept_without_location,
                location_parse_failed,
                suspected_parse_failed,
            )
            if poi_items and not parsed:
                logger.info(
                    "[amap poi] event=parse_filter_summary city={} keywords={} first_poi_keys={} "
                    "skipped_non_dict={} skipped_missing_name={} skipped_missing_identity={} location_parse_failed={}",
                    city,
                    keywords,
                    first_poi_keys or "none",
                    skipped_non_dict,
                    skipped_missing_name,
                    skipped_missing_identity,
                    location_parse_failed,
                )

            if suspected_parse_failed:
                # 原始返回看起来有业务数据但没解析出来时，不把伪空结果写进缓存。
                logger.warning(
                    "[amap poi] event=skip_empty_cache city={} keywords={} citylimit={} reason=parse_suspected_failed",
                    city,
                    keywords,
                    citylimit,
                )
            else:
                with self._cache_lock:
                    self._poi_cache[cache_key] = parsed
            return parsed

        except AmapServiceError:
            raise
        except Exception as e:
            print(f"❌ POI搜索失败: {str(e)}")
            raise AmapServiceError(f"POI搜索失败: {str(e)}") from e
    
    def get_weather(self, city: str) -> List[WeatherInfo]:
        """
        查询城市天气并转换成 WeatherInfo 列表。

        优先解析 forecast/casts 预报数据；如果没有预报，则退回 live 实况天气。
        
        Args:
            city: 城市名称
            
        Returns:
            天气信息列表
        """
        # 天气结果按城市缓存；高德可能返回 forecast/casts，也可能只返回 live 实况。
        with self._cache_lock:
            if city in self._weather_cache:
                return self._weather_cache[city]

        try:
            # 调用MCP工具
            result = self._run_mcp_tool("maps_weather", {"city": city})
            
            print(f"天气查询结果: {_preview(result)}...")
            
            payload = _extract_json_payload(result)
            error = _result_error(result, payload)
            if error:
                raise AmapServiceError(f"高德天气查询失败: {error}")

            casts = _pick_list(payload, "casts", "forecast", "forecasts")
            if casts and isinstance(casts[0], dict) and "casts" in casts[0]:
                casts = casts[0].get("casts", [])

            parsed = []
            # 优先解析预报天气，字段名兼容高德常见中英混合形式。
            for item in casts:
                if not isinstance(item, dict):
                    continue
                parsed.append(
                    WeatherInfo(
                        date=str(item.get("date") or item.get("reporttime") or ""),
                        day_weather=str(item.get("dayweather") or item.get("day_weather") or item.get("weather") or ""),
                        night_weather=str(item.get("nightweather") or item.get("night_weather") or ""),
                        day_temp=item.get("daytemp") or item.get("day_temp") or item.get("temperature") or 0,
                        night_temp=item.get("nighttemp") or item.get("night_temp") or item.get("temperature") or 0,
                        wind_direction=str(item.get("daywind") or item.get("winddirection") or ""),
                        wind_power=str(item.get("daypower") or item.get("windpower") or ""),
                    )
                )

            if parsed:
                with self._cache_lock:
                    self._weather_cache[city] = parsed
                return parsed

            lives = _pick_list(payload, "lives", "live", "data")
            parsed_lives = []
            # 没有预报时退回实况天气，至少能给 planner 一个当前天气参考。
            for item in lives:
                if not isinstance(item, dict):
                    continue
                parsed_lives.append(
                    WeatherInfo(
                        date=str(item.get("reporttime") or ""),
                        day_weather=str(item.get("weather") or ""),
                        night_weather=str(item.get("weather") or ""),
                        day_temp=item.get("temperature") or 0,
                        night_temp=item.get("temperature") or 0,
                        wind_direction=str(item.get("winddirection") or ""),
                        wind_power=str(item.get("windpower") or ""),
                    )
                )
            with self._cache_lock:
                self._weather_cache[city] = parsed_lives
            return parsed_lives

        except AmapServiceError:
            raise
        except Exception as e:
            print(f"❌ 天气查询失败: {str(e)}")
            raise AmapServiceError(f"天气查询失败: {str(e)}") from e
    
    def plan_route(
        self,
        origin_address: str,
        destination_address: str,
        origin_city: Optional[str] = None,
        destination_city: Optional[str] = None,
        route_type: str = "walking"
    ) -> Dict[str, Any]:
        """
        规划两点之间的路线。

        根据 route_type 选择步行、驾车或公交 MCP 工具，并把高德不同结构的返回
        压缩成项目统一的距离、耗时、路线类型和描述。
        
        Args:
            origin_address: 起点地址
            destination_address: 终点地址
            origin_city: 起点城市
            destination_city: 终点城市
            route_type: 路线类型 (walking/driving/transit)
            
        Returns:
            路线信息
        """
        try:
            # 根据路线类型选择工具。这里是一个映射表，根据不同的路线类型调用不同的MCP路线工具。
            tool_map = {
                "walking": "maps_direction_walking_by_address",
                "driving": "maps_direction_driving_by_address",
                "transit": "maps_direction_transit_integrated_by_address"
            }
            
            # 根据route_type选择对应的工具，默认使用walking工具
            tool_name = tool_map.get(route_type, "maps_direction_walking_by_address")
            
            # 构建参数
            arguments = {
                "origin_address": origin_address,
                "destination_address": destination_address
            }
            
            # 公共交通需要城市参数
            if route_type == "transit":
                inferred_city = origin_city or destination_city or _infer_city_from_address(
                    origin_address,
                    destination_address,
                )
                origin_city = origin_city or inferred_city
                destination_city = destination_city or inferred_city
                if not origin_city or not destination_city:
                    raise AmapServiceError("公共交通路线规划需要 origin_city 和 destination_city")
                if origin_city:
                    arguments["origin_city"] = origin_city
                if destination_city:
                    arguments["destination_city"] = destination_city
            else:
                # 其他路线类型也可以提供城市参数提高准确性
                if origin_city:
                    arguments["origin_city"] = origin_city
                if destination_city:
                    arguments["destination_city"] = destination_city
            
            # 调用MCP工具
            result = self._run_mcp_tool(tool_name, arguments)
            
            print(f"路线规划结果: {_preview(result)}...")
            
            payload = _extract_json_payload(result)
            error = _result_error(result, payload)
            if error:
                raise AmapServiceError(f"高德路线规划失败: {error}")
            if not isinstance(payload, dict) or not payload:
                raise AmapServiceError("高德路线规划失败: 未返回可解析路线结果")

            route = payload.get("route", payload) if isinstance(payload, dict) else {}
            # 路线接口在步行/驾车/公交下结构不同，这里只抽取统一的距离、耗时和步骤摘要。
            paths = _pick_list(route, "paths", "path", "transits", "data")
            first_path = paths[0] if paths and isinstance(paths[0], dict) else {}

            distance = first_path.get("distance") or route.get("distance") or 0
            duration = first_path.get("duration") or route.get("duration") or 0
            steps = first_path.get("steps") or first_path.get("segments") or []

            descriptions = []
            if isinstance(steps, list):
                for step in steps[:8]:
                    if isinstance(step, dict):
                        instruction = step.get("instruction") or step.get("walking", {}).get("instruction")
                        if instruction:
                            descriptions.append(str(instruction))

            if not first_path and not distance and not duration and not descriptions:
                raise AmapServiceError("高德路线规划失败: 未能解析路线规划结果")

            try:
                return RouteInfo(
                    distance=float(distance or 0),
                    duration=int(float(duration or 0)),
                    route_type=route_type,
                    description="; ".join(descriptions) if descriptions else f"{route_type}路线规划结果",
                ).model_dump()
            except Exception:
                return {}
            
        except AmapServiceError:
            raise
        except Exception as e:
            print(f"❌ 路线规划失败: {str(e)}")
            raise AmapServiceError(f"路线规划失败: {str(e)}") from e
    
    def geocode(self, address: str, city: Optional[str] = None) -> Optional[Location]:
        """
        地理编码：把地址转换成经纬度坐标。

        该函数主要用于地图展示或路线兜底，返回 None 表示高德没有给出可解析坐标。

        Args:
            address: 地址
            city: 城市

        Returns:
            经纬度坐标
        """
        # 地理编码主要给路线和地图展示兜底使用；未解析到坐标时缓存 None。
        cache_key = (address, city)
        with self._cache_lock:
            if cache_key in self._geocode_cache:
                return self._geocode_cache[cache_key]

        try:
            arguments = {"address": address}
            if city:
                arguments["city"] = city

            result = self._run_mcp_tool("maps_geo", arguments)

            print(f"地理编码结果: {_preview(result)}...")

            payload = _extract_json_payload(result)
            error = _result_error(result, payload)
            if error:
                raise AmapServiceError(f"高德地理编码失败: {error}")

            geocodes = _pick_list(payload, "geocodes", "data")
            if geocodes and isinstance(geocodes[0], dict):
                # 高德 geocodes 通常把坐标放在第一条的 location 字段中。
                location = _parse_location(geocodes[0].get("location"))
                with self._cache_lock:
                    self._geocode_cache[cache_key] = location
                return location

            if isinstance(payload, dict):
                location = _parse_location(payload.get("location"))
                with self._cache_lock:
                    self._geocode_cache[cache_key] = location
                return location

            with self._cache_lock:
                self._geocode_cache[cache_key] = None
            return None

        except AmapServiceError:
            raise
        except Exception as e:
            print(f"❌ 地理编码失败: {str(e)}")
            raise AmapServiceError(f"地理编码失败: {str(e)}") from e

    def get_poi_detail(self, poi_id: str) -> Dict[str, Any]:
        """
        获取 POI 详情。

        该函数按高德 poi_id 调用详情接口，尽量返回可解析 JSON；
        如果无法提取 JSON，则把原始文本包在 raw 字段中交给调用方。

        Args:
            poi_id: POI ID

        Returns:
            POI详情信息
        """
        try:
            # 详情查询直接透传高德返回，调用方只依赖其中可用的基础字段或图片字段。
            result = self._run_mcp_tool("maps_search_detail", {"id": poi_id})

            print(f"POI详情结果: {_preview(result)}...")

            payload = _extract_json_payload(result)
            error = _result_error(result, payload)
            if error:
                raise AmapServiceError(f"高德POI详情查询失败: {error}")

            # 解析结果并提取图片
            import json
            import re

            # 尝试从结果中提取JSON
            json_match = re.search(r'\{.*\}', result, re.DOTALL)
            if json_match:
                data = json.loads(json_match.group())
                return data

            return {"raw": result}

        except AmapServiceError:
            raise
        except Exception as e:
            print(f"❌ 获取POI详情失败: {str(e)}")
            raise AmapServiceError(f"获取POI详情失败: {str(e)}") from e


def get_amap_service() -> AmapService:
    """获取高德地图服务实例(单例模式)
    整个项目里：map.py 路由文件，poi.py 路由文件，都可以通过这个函数拿到一个地图服务对象。
    """
    # 单例保证 MCP 连接、缓存和限流状态在同一进程内复用。
    global _amap_service

    if _amap_service is None:
        with _amap_service_lock:
            if _amap_service is None:
                _amap_service = AmapService()

    return _amap_service


def close_amap_service() -> None:
    """关闭高德 MCP 持久连接,用于 FastAPI shutdown。

    关闭时同时清理 service 单例和底层 MCP caller，避免后端退出时残留子进程。
    """
    global _amap_service, _amap_mcp_tool

    with _amap_service_lock:
        service = _amap_service
        _amap_service = None

    tool = getattr(service, "mcp_tool", None) or _amap_mcp_tool
    if tool and hasattr(tool, "close"):
        tool.close()
    _amap_mcp_tool = None
