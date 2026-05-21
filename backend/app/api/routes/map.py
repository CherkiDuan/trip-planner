"""地图服务API路由
这个文件是一个 FastAPI 路由文件，专门对外提供“地图服务”相关的 HTTP 接口。
路由文件本身不直接访问高德接口，而是调用 amap_service.py 服务层来完成具体业务。
它主要封装了 4 类能力：
POI 搜索：搜索景点、餐厅、酒店等兴趣点
天气查询：查询某个城市天气
路线规划：规划起点到终点之间的路线
健康检查：检查地图服务本身是否可用
"""

from fastapi import APIRouter, HTTPException, Query
from typing import Optional
from ...models.schemas import (
    POISearchRequest,
    POISearchResponse,
    RouteRequest,
    RouteResponse,
    WeatherResponse
)
from ...services.amap_service import get_amap_service

#创建一个地图服务路由组。
router = APIRouter(prefix="/map", tags=["地图服务"])

#注册一个 GET 接口：/map/poi，根据关键词和城市搜索 POI。
@router.get(
    "/poi",
    response_model=POISearchResponse,
    summary="搜索POI",
    description="根据关键词搜索POI(兴趣点)"
)
async def search_poi(
    keywords: str = Query(..., description="搜索关键词", examples=["故宫"]),
    city: str = Query(..., description="城市", examples=["北京"]),
    citylimit: bool = Query(True, description="是否限制在城市范围内")
):
    """
    搜索 POI。

    这是给前端或调试页面直接调用的地图搜索接口，内部转交 AmapService.search_poi，
    不参与 Agent tool calling 的 JSON 包装逻辑。
    
    Args:
        keywords: 搜索关键词
        city: 城市
        citylimit: 是否限制在城市范围内
        
    Returns:
        POI搜索结果
    """
    try:
        # 获取地图服务实例；真实高德调用和缓存逻辑都在 service 层。
        service = get_amap_service()
        
        # 搜索POI
        pois = service.search_poi(keywords, city, citylimit)
        
        return POISearchResponse(
            success=True,
            message="POI搜索成功",
            data=pois
        )
        
    except Exception as e:
        print(f"❌ POI搜索失败: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"POI搜索失败: {str(e)}"
        )


@router.get(
    "/weather",
    response_model=WeatherResponse,
    summary="查询天气",
    description="查询指定城市的天气信息"
)
async def get_weather(
    city: str = Query(..., description="城市名称", examples=["北京"])
):
    """
    查询城市天气。

    这个接口直接暴露高德天气服务，返回 WeatherResponse 供前端或人工调试使用。
    
    Args:
        city: 城市名称
        
    Returns:
        天气信息
    """
    try:
        # 获取地图服务实例；天气缓存和 forecast/live 解析在 AmapService 中完成。
        service = get_amap_service()
        
        # 查询天气
        weather_info = service.get_weather(city)
        
        return WeatherResponse(
            success=True,
            message="天气查询成功",
            data=weather_info
        )
        
    except Exception as e:
        print(f"❌ 天气查询失败: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"天气查询失败: {str(e)}"
        )


@router.post(
    "/route",
    response_model=RouteResponse,
    summary="规划路线",
    description="规划两点之间的路线"
)
async def plan_route(request: RouteRequest):
    """
    规划两点之间路线。

    API 层只接收 RouteRequest 并返回 RouteResponse，路线类型映射和高德结果解析交给 service。
    
    Args:
        request: 路线规划请求
        
    Returns:
        路线信息
    """
    try:
        # 获取服务实例；步行/驾车/公交工具选择在 AmapService.plan_route 内处理。
        service = get_amap_service()
        
        # 规划路线
        route_info = service.plan_route(
            origin_address=request.origin_address,
            destination_address=request.destination_address,
            origin_city=request.origin_city,
            destination_city=request.destination_city,
            route_type=request.route_type
        )
        
        return RouteResponse(
            success=bool(route_info),
            message="路线规划成功" if route_info else "未能解析路线规划结果",
            data=route_info or None
        )
        
    except Exception as e:
        print(f"❌ 路线规划失败: {str(e)}")
        raise HTTPException(
            status_code=500,
            detail=f"路线规划失败: {str(e)}"
        )


@router.get(
    "/health",
    summary="健康检查",
    description="检查地图服务是否正常"
)
async def health_check():
    """检查地图服务及 MCP 工具是否能初始化。"""
    try:
        # 检查服务是否可用
        service = get_amap_service()
        
        return {
            "status": "healthy",
            "service": "map-service",
            "mcp_tools_count": len(service.mcp_tool._available_tools)
        }
    except Exception as e:
        raise HTTPException(
            status_code=503,
            detail=f"服务不可用: {str(e)}"
        )
