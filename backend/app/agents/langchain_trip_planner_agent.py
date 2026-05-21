"""
项目的 Agent 总控制器大脑，负责初始化/创建 Agent、执行规划与工具调用、解析 JSON、校验结果。
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any

from pydantic import ValidationError

from .context import ContextSectionSummary, PlanningContextBuilder
from .skills import build_skill_guidance
from ..config import get_settings
from ..model.factory import get_chat_model
from ..models.schemas import TripPlan, TripRequest
from ..rag.rag_service import reset_current_rag_provider, set_current_rag_provider
from ..utils.logger import logger
from ..utils.prompt_loader import load_trip_planner_prompt
from .middleware import get_agent_middleware
from .tools import get_trip_planning_tools


class LangChainTripPlanner:
    """使用 LangChain create_agent 的旅行规划门面。

    这个类是后端旅行规划主链路的核心编排器：接收 TripRequest，
    组装上下文，调用 LangChain Agent，最后把模型输出转换成 TripPlan。
    """

    agent_name = "LangChain旅行规划助手"
    framework = "langchain"

    def __init__(self):
        """初始化 planner 所需的配置、工具、middleware 和 LangChain agent。"""
        # 初始化时一次性准备模型、工具和 middleware；失败原因会留到 plan_trip 阶段统一暴露。
        self.settings = get_settings()
        self.tools = get_trip_planning_tools()
        self.middleware = get_agent_middleware()
        self.agent = None
        self.model = None
        self.initialization_error = ""
        self._init_agent()

    def _init_agent(self):
        """创建 LangChain Agent 实例。

        该函数把聊天模型、旅行工具、系统 prompt 和 middleware 接到 create_agent 上，
        是 planner 真正具备模型调用与工具调用能力的初始化步骤。
        """
        try:
            from langchain.agents import create_agent

            self.model = get_chat_model()
            self.agent = create_agent(
                model=self.model,
                tools=self.tools,
                # 系统提示词在这里注入；而上下文内容由 _build_planning_query 生成后作为 user message 传入。
                # 这里并非直接拼接上了用户请求中的mode提示词，而是拼接了配置项中的默认模式提示词。
                # 拼接真正的用户请求mode提示词的操作是agent在调用model时，由动态提示词中间件自动拼接的。
                # 这样传给对话模型的系统提示词，就是main提示词+真正的用户请求模式提示词了。
                # 我们agent和chat model的系统提示词，都是采用了main提示词+mode提示词的方式，二者的系统提示词中的main部分是相同的
                system_prompt=load_trip_planner_prompt(self.settings.planning_mode),
                middleware=self.middleware,
            )
            logger.info(
                "[planner] event=agent_init success=True tools={} middleware={}",
                len(self.tools),
                len(self.middleware),
            )
        except Exception as exc:
            self.initialization_error = str(exc)
            logger.warning(
                "[planner] event=agent_init success=False error_type={} error={}",
                type(exc).__name__,
                self._preview_text(str(exc)),
            )

    def plan_trip(self, request: TripRequest) -> TripPlan:
        """根据前端提交的 TripRequest 生成结构化 TripPlan。

        这是 `/api/trip/plan` 最终调用的主入口，负责串起模式识别、上下文构建、
        Agent invoke、JSON 抽取、normalize 和 Pydantic schema 校验。
        """
        # 这个主入口函数只做编排：确定模式、构造上下文作为query、调用 agent、再把模型输出解析成 TripPlan并返回。
        mode = self._resolve_planning_mode(request)
        logger.info(
            "[planner] event=plan_start city={} days={} planning_mode={} knowledge_enabled={} "
            "knowledge_vector_store={} memory_enabled={} memory_mode={}",
            request.city,
            request.travel_days,
            mode,
            request.knowledge_enabled,
            request.knowledge_vector_store or "default",
            request.memory_enabled,
            request.memory_mode,
        )
        # 用户查询（即user message）为 contextBulider 构建的上下文内容
        query = self._build_planning_query(request, mode)

        if not self.agent:
            reason = self.initialization_error or "未知初始化错误"
            raise RuntimeError(f"LangChain Agent 初始化失败: {reason}")

        try:
            response_text = self._run_agent(
                query,
                mode,
                request.knowledge_enabled,
                request.knowledge_vector_store,
            )
            return self._parse_response(response_text, request)
        except Exception as exc:
            logger.opt(exception=True).error(
                "[planner] event=planning_failed fallback=False error_type={} error={}",
                type(exc).__name__,
                self._preview_text(str(exc)),
            )
            raise RuntimeError(f"LangChain Agent 规划失败: {exc}") from exc

    def _run_agent(
        self,
        query: str,
        mode: str,
        knowledge_enabled: bool,
        knowledge_vector_store: str | None = None,
    ) -> str:
        """把已组装好的 user message（上下文/query） 交给 LangChain Agent 执行。

        该函数负责设置本轮 runtime context，例如 planning_mode、知识库开关和 RAG provider，
        让 middleware 和工具能读到当前请求状态。
        """
        # agent 接收 messages 作为输入；context 用于 middleware / tool 读取本轮状态。
        input_dict = {"messages": [{"role": "user", "content": query}]}
        # 注意，这里的context 和我们的 contextBuilder 构建的上下文不是一个东西
        context = {
            "planning_mode": mode,
            "knowledge_enabled": knowledge_enabled,
            "knowledge_vector_store": knowledge_vector_store,
        }
        provider_token = set_current_rag_provider(knowledge_vector_store)
        logger.info(
            "[planner] event=agent_invoke planning_mode={} knowledge_enabled={} "
            "knowledge_vector_store={} query_chars={}",
            mode,
            knowledge_enabled,
            knowledge_vector_store or "default",
            len(query),
        )

        try:
            try:
                # 新版 LangChain 支持 context；旧版不支持时降级为普通 invoke。
                # 这里才正式调用 invoke
                result = self.agent.invoke(input_dict, context=context)
            except TypeError:
                result = self.agent.invoke(input_dict)
        finally:
            reset_current_rag_provider(provider_token)

        if isinstance(result, dict) and result.get("messages"):
            latest_message = result["messages"][-1]
            content = getattr(latest_message, "content", latest_message)
            logger.info(
                "[planner] event=agent_response response_chars={}",
                len(str(content)),
            )
            return str(content)

        logger.info("[planner] event=agent_response response_chars={}", len(str(result)))
        return str(result)

    def _resolve_planning_mode(self, request: TripRequest) -> str:
        """解析本次旅行规划应该使用的 planning mode。

        如果前端明确传了 planning_mode，就直接使用；否则会根据用户偏好和自由文本，
        轻量推断 budget、family、culture、food、relaxed 等模式。
        """
        # 如果前端没有显式传 planning_mode，就根据偏好文本做一个轻量意图判断。
        if request.planning_mode:
            return request.planning_mode

        text = f"{' '.join(request.preferences)} {request.free_text_input or ''}"
        if any(keyword in text for keyword in ["省钱", "低价", "便宜", "预算"]):
            return "budget"
        if any(keyword in text for keyword in ["亲子", "儿童", "老人", "父母", "家庭"]):
            return "family"
        if any(keyword in text for keyword in ["历史", "文化", "博物馆", "艺术"]):
            return "culture"
        if any(keyword in text for keyword in ["美食", "小吃", "餐厅"]):
            return "food"
        if any(keyword in text for keyword in ["轻松", "休闲", "慢节奏"]):
            return "relaxed"

        return self.settings.planning_mode

    def _build_planning_query(self, request: TripRequest, mode: str) -> str:
        """构造最终发送给 Agent 的 user message（query）。

        该函数会把 TripRequest、planning_mode、memory、skills、RAG 使用要求等信息
        交给 PlanningContextBuilder 组装成分 section 的上下文文本。
        组装后的上下文就是 user message。
        """
        # 最终传给模型的 user message 由 ContextBuilder 统一组装，skills 会作为其中一个 section 注入。
        skill_guidance = self._build_skill_guidance(request, mode)
        self._log_memory_skip_if_needed(request)
        builder = PlanningContextBuilder()

        if all(
            hasattr(builder, attr)
            for attr in ("build_sections", "summarize_sections", "render_sections")
        ):
            sections = builder.build_sections(request, mode, skill_guidance=skill_guidance)
            summaries = builder.summarize_sections(sections)
            self._log_context_summary(request, mode, summaries)
            return builder.render_sections(sections)

        return builder.build(request, mode, skill_guidance=skill_guidance)

    def _build_skill_guidance(self, request: TripRequest, mode: str) -> str:
        """为本次请求选择并生成 skill 注入文本。

        它调用 skills 子系统完成加载、打分和组合。最终返回选中的skill的拼接后字符串。
        """
        try:
            return build_skill_guidance(request, mode)
        except Exception as exc:
            logger.warning(
                "[skills] event=guidance_failed selected=- blocked=- injected=False error_type={} error={}",
                type(exc).__name__,
                self._preview_text(str(exc)),
            )
            return ""

    def _parse_response(self, response: str, request: TripRequest) -> TripPlan:
        """把 Agent 回复的文本内容解析并校验成 TripPlan。

        模型可能返回 Markdown 包裹的 JSON 或附带说明文字，本函数负责提取 JSON、
        做最小字段归一化，再交给 Pydantic 确认外部响应结构合法（使用Pydantic包自带的model_validate函数）。
        """
        #抽取json
        json_str = self._extract_json(response)
        data = json.loads(json_str)
        #字段归一化
        normalized_data = self._normalize_trip_plan_data(data)
        try:
            #Pydantic 校验
            return TripPlan.model_validate(normalized_data)
        except ValidationError as exc:
            logger.warning(
                "[schema] event=validation_failed errors={}",
                self._format_validation_errors(exc),
            )
            raise

    def _normalize_trip_plan_data(self, data: dict[str, Any]) -> dict[str, Any]:
        """在 Pydantic 校验前修正模型输出中的小漂移。

        该函数专门处理模型常见但不影响语义的小格式问题，例如酒店评分类型、
        天气温度字符串、预算 float、以及明显伪造的 poi_id。
        """
        if not isinstance(data, dict):
            logger.info("[normalize] event=completed changed=0 fields=-")
            return data

        changes: list[str] = []

        for day_index, day in enumerate(data.get("days") or []):
            if not isinstance(day, dict):
                continue

            hotel = day.get("hotel")
            if isinstance(hotel, dict):
                if isinstance(hotel.get("rating"), (int, float)):
                    before = hotel["rating"]
                    hotel["rating"] = str(before)
                    self._record_normalize_change(
                        changes,
                        f"days[{day_index}].hotel.rating",
                        before,
                        hotel["rating"],
                    )
                if "price_range" in hotel and not isinstance(hotel.get("price_range"), str):
                    before = hotel["price_range"]
                    hotel["price_range"] = str(before)
                    self._record_normalize_change(
                        changes,
                        f"days[{day_index}].hotel.price_range",
                        before,
                        hotel["price_range"],
                    )

            for attraction_index, attraction in enumerate(day.get("attractions") or []):
                if not isinstance(attraction, dict):
                    continue
                if self._is_fake_poi_id(attraction.get("poi_id")):
                    changes.append(f"days[{day_index}].attractions[{attraction_index}].poi_id:fake->empty")
                    attraction["poi_id"] = ""

        for weather_index, weather in enumerate(data.get("weather_info") or []):
            if not isinstance(weather, dict):
                continue
            for key in ("day_temp", "night_temp"):
                before = weather.get(key)
                after = self._normalize_temperature(before)
                weather[key] = after
                if before != after or type(before) is not type(after):
                    self._record_normalize_change(
                        changes,
                        f"weather_info[{weather_index}].{key}",
                        before,
                        after,
                    )

        budget = data.get("budget")
        if isinstance(budget, dict):
            for key in (
                "total_attractions",
                "total_hotels",
                "total_meals",
                "total_transportation",
                "total",
            ):
                if isinstance(budget.get(key), float):
                    before = budget[key]
                    budget[key] = int(before)
                    self._record_normalize_change(
                        changes,
                        f"budget.{key}",
                        before,
                        budget[key],
                    )

        logger.info(
            "[normalize] event=completed changed={} fields={}",
            len(changes),
            self._join_observation_items(changes),
        )
        return data

    def _record_normalize_change(
        self,
        changes: list[str],
        path: str,
        before: Any,
        after: Any,
    ) -> None:
        """记录一次 normalize 字段改写。

        日志只保留字段路径和类型变化，便于排查 schema 问题，
        不打印完整 TripPlan，避免日志膨胀。
        """
        # 只记录字段路径和类型变化，不把完整行程内容写进日志，避免日志过长。
        changes.append(f"{path}:{type(before).__name__}->{type(after).__name__}")

    def _normalize_temperature(self, value: Any) -> Any:
        """把温度字段中的纯数字字符串转换成 int。"""
        if isinstance(value, str):
            text = value.replace("°C", "").replace("℃", "").replace("°", "").strip()
            if re.fullmatch(r"-?\d+", text):
                return int(text)
        return value

    def _is_fake_poi_id(self, value: Any) -> bool:
        """判断模型输出的 poi_id 是否像占位符，而不是高德真实 POI ID。"""
        if not isinstance(value, str):
            return False
        return bool(re.fullmatch(r"B0{3,}\d+", value.strip()))

    def _extract_json(self, response: str) -> str:
        """从 Agent 的文本响应中提取 JSON 字符串。

        该函数兼容 ```json 代码块、普通代码块，以及正文中直接出现的 JSON 对象。
        """
        # 优先识别代码块中的 JSON；没有代码块时，再从全文中截取第一段大括号对象。
        if "```json" in response:
            json_start = response.find("```json") + 7
            json_end = response.find("```", json_start)
            return response[json_start:json_end].strip()

        if "```" in response:
            json_start = response.find("```") + 3
            json_end = response.find("```", json_start)
            return response[json_start:json_end].strip()

        if "{" in response and "}" in response:
            json_start = response.find("{")
            json_end = response.rfind("}") + 1
            return response[json_start:json_end]

        raise ValueError("Agent响应中未找到JSON数据")

    def _log_context_summary(
        self,
        request: TripRequest,
        mode: str,
        summaries: list[ContextSectionSummary],
    ) -> None:
        """记录本次 planner 上下文各 section 的注入摘要。

        它告诉我们 Evidence、Memory、Skills 是否注入，以及哪些 section 为空，
        但不会打印完整 prompt 内容。
        """
        # planner 统一消费 builder 的 section 摘要，builder 本身保持“只装配、不复杂打日志”。
        by_title = {summary.title: summary for summary in summaries}
        evidence_injected = self._section_injected(by_title.get("Evidence"))
        memory_injected = self._section_injected(by_title.get("Memory"))
        skills_injected = self._section_injected(by_title.get("Skills"))
        empty_sections = [summary.title for summary in summaries if summary.is_empty]
        none_sections = [summary.title for summary in summaries if summary.is_none]

        logger.info(
            "[context] event=sections planning_mode={} knowledge_enabled={} knowledge_vector_store={} "
            "memory_mode={} evidence_injected={} memory_injected={} skills_injected={} "
            "empty_sections={} none_sections={} section_count={}",
            mode,
            request.knowledge_enabled,
            request.knowledge_vector_store or "default",
            request.memory_mode,
            evidence_injected,
            memory_injected,
            skills_injected,
            self._join_observation_items(empty_sections),
            self._join_observation_items(none_sections),
            len(summaries),
        )

    def _section_injected(self, summary: ContextSectionSummary | None) -> bool:
        """判断某个 context section 是否真正注入了有效内容。"""
        return bool(summary and not summary.is_empty and not summary.is_none)

    def _log_memory_skip_if_needed(self, request: TripRequest) -> None:
        """当 memory 被请求关闭或模式为 none 时记录原因。

        TravelMemoryService 只会在需要构建 memory context 时打日志，
        所以这里补上未进入 memory 服务时的观测信息。
        """
        # memory 被关闭或模式为 none 时，主动打出原因，方便区分“无数据”和“没启用”。
        reason = ""
        if not request.memory_enabled:
            reason = "request_disabled"
        elif request.memory_mode == "none":
            reason = "memory_mode_none"

        if reason:
            logger.info(
                "[memory] event=context memory_enabled={} memory_mode={} reason={} "
                "short_term=False episodic=False profile=False",
                request.memory_enabled,
                request.memory_mode,
                reason,
            )

    def _format_validation_errors(self, exc: ValidationError) -> str:
        """把 Pydantic 校验错误压缩成适合日志展示的字段路径摘要。"""
        items = []
        for error in exc.errors()[:5]:
            loc = ".".join(str(part) for part in error.get("loc", ())) or "-"
            items.append(f"{loc}:{error.get('type', 'unknown')}")
        if len(exc.errors()) > 5:
            items.append(f"...(+{len(exc.errors()) - 5})")
        return self._join_observation_items(items)

    def _join_observation_items(self, items: list[str]) -> str:
        """把观测字段列表拼成稳定日志字符串。"""
        return "|".join(items) if items else "-"

    def _preview_text(self, text: str, limit: int = 300) -> str:
        """生成短文本预览，避免异常日志过长。"""
        text = (text or "").replace("\n", " ").strip()
        return text[:limit]

    def health(self) -> dict[str, Any]:
        """返回 Agent 健康信息。"""
        # 给 /trip/health 使用，暴露当前 planner 是否初始化成功以及工具数量。
        return {
            "status": "healthy" if self.agent else "degraded",
            "service": "trip-planner",
            "framework": self.framework,
            "agent_name": self.agent_name,
            "tools_count": len(self.tools),
            "middleware_count": len(self.middleware),
            "initialization_error": self.initialization_error,
        }


@lru_cache(maxsize=1)
def get_langchain_trip_planner_agent() -> LangChainTripPlanner:
    """获取 LangChain 旅行规划 Agent 单例。"""
    # 使用 lru_cache 保持进程内单例，避免每个请求重复初始化模型和工具。
    return LangChainTripPlanner()
