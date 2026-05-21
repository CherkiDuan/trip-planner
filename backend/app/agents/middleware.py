"""LangChain Agent middleware。
给 Agent 增加工具调用日志、模型调用前日志和动态 prompt。
"""

from __future__ import annotations

from typing import Callable

from ..utils.logger import logger
from ..utils.prompt_loader import load_trip_planner_prompt


def get_agent_middleware():
    """创建 LangChain Agent 的 middleware 列表。

    这些 middleware 不是业务工具本身，而是在 Agent 调用模型和工具前后做观测与动态 prompt 切换。
    如果当前 LangChain 版本不支持相关 API，就返回空列表，让主链路继续运行。
    """
    try:
        from langchain.agents import AgentState
        from langchain.agents.middleware import before_model, dynamic_prompt, wrap_tool_call, ModelRequest
        from langchain.tools.tool_node import ToolCallRequest
        from langchain_core.messages import ToolMessage
        from langgraph.runtime import Runtime
        from langgraph.types import Command
    except Exception as exc:
        logger.warning(f"[agent middleware]当前LangChain middleware不可用: {exc}")
        return []

    @wrap_tool_call
    def monitor_tool(
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command],
    ) -> ToolMessage | Command:
        """包裹每一次工具调用，用于记录工具名、入参和调用结果状态。"""
        tool_name = request.tool_call["name"]
        logger.info(f"[tool monitor]执行工具: {tool_name}")
        logger.info(f"[tool monitor]传入参数: {request.tool_call.get('args', {})}")
        try:
            result = handler(request)
            logger.info(f"[tool monitor]工具{tool_name}调用成功")
            return result
        except Exception as exc:
            logger.error(f"[tool monitor]工具{tool_name}调用失败: {exc}")
            raise

    @before_model
    def log_before_model(state: AgentState, runtime: Runtime):
        """模型调用前记录 messages 数量，方便发现 Agent 是否陷入工具循环。"""
        messages = state.get("messages", [])
        logger.info(f"[log_before_model]即将调用模型,消息数: {len(messages)}")
        if messages:
            latest = messages[-1]
            logger.debug(f"[log_before_model]{type(latest).__name__} | {getattr(latest, 'content', '')}")
        return None

    @dynamic_prompt
    def planning_prompt_switch(request: ModelRequest):
        """根据本轮 runtime.context 中的 planning_mode 选择系统提示词。
        调用时机是在agent每次model(LLM).invoke之前。即动态更换的是对话模型的提示词，而不是换Agent的提示词。
        更换的提示词并非单独是mode提示词，而是main+mode的拼接（由load_trip_planner_prompt函数实现）
        """
        mode = request.runtime.context.get("planning_mode", "default")
        return load_trip_planner_prompt(mode)

    return [monitor_tool, log_before_model, planning_prompt_switch]
