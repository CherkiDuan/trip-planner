"""
旅行历史与记忆 API。
历史记录和城市记忆接口。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from typing import Optional

from ...memory.travel_memory import TravelMemoryError, get_travel_memory_service


router = APIRouter(prefix="/trip", tags=["旅行记忆"])


class TripHistoryItem(BaseModel):
    """历史行程列表中的简要条目。"""

    id: int
    city: str
    start_date: str
    end_date: str
    planning_mode: Optional[str] = None
    knowledge_vector_store: Optional[str] = None
    created_at: str


class TripHistoryListResponse(BaseModel):
    """历史行程列表响应。"""

    success: bool
    items: list[TripHistoryItem] = Field(default_factory=list)


class TripHistoryDetailResponse(BaseModel):
    """单条历史行程详情响应。"""

    success: bool
    item: dict


class TripMemoryResponse(BaseModel):
    """城市记忆响应，给前端查看长期记忆使用。"""

    success: bool
    city: str
    attractions: list[dict] = Field(default_factory=list)
    summary: str = ""


class TripHistoryDeleteResponse(BaseModel):
    """删除历史行程后的响应。"""

    success: bool
    message: str


@router.get("/history", response_model=TripHistoryListResponse, summary="查看历史行程")
async def list_trip_history(limit: int = Query(default=30, ge=1, le=100)):
    # 这里只做分页数量限制，历史读取逻辑集中在 TravelMemoryService。
    items = get_travel_memory_service().list_history(limit=limit)
    return TripHistoryListResponse(success=True, items=items)


@router.get("/history/{history_id}", response_model=TripHistoryDetailResponse, summary="查看历史行程详情")
async def get_trip_history(history_id: int):
    try:
        # 未找到历史记录时转换成 404，让前端能明确区分空结果和服务错误。
        item = get_travel_memory_service().get_history(history_id)
        return TripHistoryDetailResponse(success=True, item=item)
    except TravelMemoryError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/history/{history_id}", response_model=TripHistoryDeleteResponse, summary="删除历史行程")
async def delete_trip_history(history_id: int):
    try:
        # 删除历史记录会由 memory service 同步维护底层 SQLite 数据。
        get_travel_memory_service().delete_history(history_id)
        return TripHistoryDeleteResponse(success=True, message="历史行程已删除")
    except TravelMemoryError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/memory", response_model=TripMemoryResponse, summary="查看城市旅行记忆")
async def get_trip_memory(city: str = Query(default="", description="城市名称")):
    # city 为空时返回全局/默认视角的旅行记忆摘要。
    memory = get_travel_memory_service().get_city_memory(city or None)
    return TripMemoryResponse(
        success=True,
        city=memory["city"],
        attractions=memory["attractions"],
        summary=memory["summary"],
    )
