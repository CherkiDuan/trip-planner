"""
旅行规划API路由
这个文件是一个 FastAPI 路由文件，作用是：对外提供“旅行规划服务”的 HTTP 接口。
前端可以访问这些接口：
POST /trip/plan：提交旅行需求，生成旅行计划
GET /trip/health：检查这个服务是否正常

这个文件只负责 API 接入层（白话：上传下达），不负责业务细节（业务细节由 agents 模块或服务层处理）。它主要做的是：
1. 输入校验
通过 TripRequest 接收并校验（FastAPI自动校验）用户输入。
2. 调用业务逻辑
调用 get_langchain_trip_planner_agent() 和 agent.plan_trip(request)。
3. 输出格式统一
通过 TripPlanResponse 统一返回格式。
"""

import asyncio
import os

from fastapi import APIRouter, HTTPException
from starlette.concurrency import run_in_threadpool
from ...models.schemas import (
    TripRequest,
    TripPlanResponse
)
from ...agents.langchain_trip_planner_agent import get_langchain_trip_planner_agent
from ...memory.travel_memory import get_travel_memory_service
from ...utils.logger import logger

_TRIP_PLAN_TIMEOUT_SECONDS = float(os.getenv("TRIP_PLAN_TIMEOUT", "120"))

#创建了一个路由组。这个路由组下的所有接口，URL 都会自动带上 /trip 前缀。
router = APIRouter(prefix="/trip", tags=["旅行规划"])

#这段代码的作用是把下面那个函数注册成一个 POST 接口，URL 是 /trip/plan。
@router.post(
    "/plan",
    response_model=TripPlanResponse,    #表示这个接口返回的数据应该符合 TripPlanResponse 这个模型。
    summary="生成旅行计划",
    description="根据用户输入的旅行需求,生成详细的旅行计划"
)
async def plan_trip(request: TripRequest):  #async 表示这是一个异步函数。请求体 request 会被 FastAPI 自动解析为 TripRequest 对象。
    """
    接收前端旅行表单并生成旅行计划。

    这是项目最核心的 HTTP 入口：FastAPI 先把请求校验成 TripRequest，
    然后调用 LangChainTripPlanner.plan_trip，最后包装成 TripPlanResponse 返回给前端。

    Args:
        request: 旅行请求参数

    Returns:
        旅行计划响应
    """
    try:
        logger.info(f"[trip api]收到旅行规划请求: {request.city} {request.start_date}-{request.end_date} {request.travel_days}天")

        # 获取Agent实例
        agent = get_langchain_trip_planner_agent()

        # 生成旅行计划。planner 是同步调用，因此放入线程池，并在 API 层套总超时。
        trip_plan = await asyncio.wait_for(
            run_in_threadpool(agent.plan_trip, request),
            timeout=_TRIP_PLAN_TIMEOUT_SECONDS,
        )
        try:
            # 行程生成成功后写入历史记忆；保存失败不影响本次主响应。
            get_travel_memory_service().save_trip(
                request=request,
                plan=trip_plan,
                planning_mode=request.planning_mode,
            )
        except Exception as memory_exc:
            logger.warning(f"[trip api]历史记忆保存失败,不影响本次行程返回: {memory_exc}")
        logger.info("[trip api]旅行计划生成完成")

        #这里把结果包装成一个统一响应格式。
        return TripPlanResponse(
            success=True,
            message="旅行计划生成成功",
            data=trip_plan
        )

    except asyncio.TimeoutError:
        logger.error(f"[trip api]旅行规划请求超时: timeout={_TRIP_PLAN_TIMEOUT_SECONDS}s")
        raise HTTPException(
            status_code=504,
            detail=f"生成旅行计划超时: 超过 {_TRIP_PLAN_TIMEOUT_SECONDS:g} 秒未完成"
        )
    except RuntimeError as e:
        logger.error(f"[trip api]Agent服务暂不可用: {str(e)}")
        raise HTTPException(
            status_code=503,
            detail=f"生成旅行计划失败: {str(e)}"
        )
    except Exception as e:
        logger.error(f"[trip api]生成旅行计划发生未知错误: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"生成旅行计划失败: {str(e)}"
        )


@router.get(
    "/health",
    summary="健康检查",
    description="检查旅行规划服务是否正常"
)
async def health_check():
    """检查旅行规划 Agent 当前是否可用。"""
    try:
        # 检查 Agent 和已注册工具是否可用，供前端或部署探活使用。
        agent = get_langchain_trip_planner_agent()
        return agent.health()
    except Exception as e:
        raise HTTPException(
            status_code=503,
            detail=f"服务不可用: {str(e)}"
        )
