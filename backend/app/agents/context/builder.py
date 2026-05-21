"""LangChain 旅行规划上下文组装器，构造 Agent 的输入。
把用户请求、Memory、Skills、Schema 等组装成 Agent 输入上下文。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from ...models.schemas import TripRequest


MemoryContextProvider = Callable[[TripRequest, str], str]


@dataclass(frozen=True)
class ContextSection:
    """规划上下文中的一个命名区块。

    每个区块最终会渲染成 Markdown 二级标题，帮助模型按主题读取输入。
    """

    title: str
    content: str

    def render(self) -> str:
        """把区块渲染成最终 prompt 中的一段 Markdown 文本。"""
        return f"## {self.title}\n{self.content.strip()}"


@dataclass(frozen=True)
class ContextSectionSummary:
    """上下文区块的轻量观测摘要。

    planner 用它记录哪些 section 注入了内容，但不会打印完整上下文正文。
    """

    title: str
    is_empty: bool
    is_none: bool
    char_count: int


class PlanningContextBuilder:
    """
    上下文构造器。
    构造发送给 Agent 的 user context。

    builder 只负责装配 section，不负责调用模型、工具或写复杂日志。
    """

    # 这些section，大部分都是一开始就将内容注入上下文section，作为agent.invoke的用户消息的
    # 只有Evidence并非是将rag内容注入，而是一句话，提示大模型去调用rag工具，然后让rag结果作为ToolMessage返回
    # rag的query是agent调用rag检索时自行总结的。所以其他加分项都是agent运行前就注入，只有rag是运行时注入。
    section_titles = (
        "Role & Policies",
        "Task",
        "State",
        "Evidence",
        "Memory",
        "Skills",
        "Output Schema",
    )

    def __init__(self, memory_context_provider: MemoryContextProvider | None = None):
        """初始化上下文构造器。

        memory_context_provider 主要用于测试或替换记忆来源；生产环境默认调用 TravelMemoryService。
        """
        self.memory_context_provider = memory_context_provider

    def build(self, request: TripRequest, mode: str, skill_guidance: str = "") -> str:
        """构建完整的 planner user context 文本。

        这是 builder 的高层入口，会先生成多个 ContextSection，
        再统一渲染成发送给 LangChain Agent 的用户消息。
        """
        # 对外的便捷入口：先拆成多个 section，再渲染成最终 user message。
        sections = self.build_sections(request, mode, skill_guidance=skill_guidance)
        return self.render_sections(sections)

    def render_sections(self, sections: list[ContextSection]) -> str:
        """把多个上下文 section 拼接成最终 prompt 字符串。"""
        # 所有上下文 section 统一使用二级标题，方便模型和日志按块理解输入。
        rendered_sections = "\n\n".join(section.render() for section in sections)
        return f"请为以下用户生成结构化旅行计划:\n\n{rendered_sections}\n"

    def summarize_sections(self, sections: list[ContextSection]) -> list[ContextSectionSummary]:
        """生成上下文 section 的观测摘要。

        planner 用它判断 Evidence、Memory、Skills 等 section 是否为空，
        但不读取或打印完整正文。
        """
        # builder 只产出轻量摘要；真正的日志由 planner 统一打印，避免职责漂移。
        summaries = []
        for section in sections:
            content = section.content.strip()
            summaries.append(
                ContextSectionSummary(
                    title=section.title,
                    is_empty=not content,
                    is_none=content == "无",
                    char_count=len(content),
                )
            )
        return summaries

    def build_sections(
        self,
        request: TripRequest,
        mode: str,
        skill_guidance: str = "",
    ) -> list[ContextSection]:
        """把一次旅行请求拆成固定顺序的上下文区块。"""
        # section 顺序就是模型看到的信息顺序：规则、任务、状态、证据、记忆、skills、输出要求。
        return [
            ContextSection("Role & Policies", self._build_role_and_policies()),
            ContextSection("Task", self._build_task(request)),
            ContextSection("State", self._build_state(request, mode)),
            ContextSection("Evidence", self._build_evidence(request)),
            ContextSection("Memory", self._build_memory(request, mode)),
            ContextSection("Skills", self._build_skills(skill_guidance)),
            ContextSection("Output Schema", self._build_output_schema()),
        ]

    def _build_role_and_policies(self) -> str:
        """生成角色与基础规则 section。"""
        return "遵循系统提示词、当前规划模式提示词和工具调用要求。"

    def _build_task(self, request: TripRequest) -> str:
        """生成用户旅行任务 section。

        该 section 负责把前端表单里的城市、日期、天数、交通、住宿、
        偏好和自由文本整理成模型容易阅读的任务描述。
        """
        # 把 TripRequest 中的用户显式需求整理成人类可读字段，减少模型误读输入结构。
        preferences = ", ".join(request.preferences) if request.preferences else "无"
        extra = request.free_text_input or "无"
        return "\n".join(
            [
                f"城市: {request.city}",
                f"开始日期: {request.start_date}",
                f"结束日期: {request.end_date}",
                f"旅行天数: {request.travel_days}",
                f"交通方式: {request.transportation}",
                f"住宿偏好: {request.accommodation}",
                f"旅行偏好: {preferences}",
                f"额外要求: {extra}",
            ]
        )

    def _build_state(self, request: TripRequest, mode: str) -> str:
        """生成本次运行状态 section。

        这里告诉模型当前 planning_mode、知识库 provider 和记忆模式，
        让模型理解本轮请求应该按什么策略规划。
        """
        # State 描述本次运行的开关状态，例如规划模式、知识库 provider 和记忆模式。
        knowledge_vector_store = request.knowledge_vector_store or "后端默认"
        return "\n".join(
            [
                f"规划模式: {mode}",
                f"知识库向量库: {knowledge_vector_store}",
                f"记忆模式: {request.memory_mode}",
            ]
        )

    def _build_evidence(self, request: TripRequest) -> str:
        """生成知识库使用要求 section。

        它不直接执行 RAG 检索，只告诉 Agent 本轮是否应该调用 travel_knowledge_search 工具。
        """
        # Evidence 只告诉模型本轮是否应该使用 RAG 工具，不在这里直接塞检索结果。
        knowledge_instruction = (
            "请调用 travel_knowledge_search 补充旅行建议。"
            if request.knowledge_enabled
            else "不要调用旅行知识库工具。"
        )
        return f"知识库要求: {knowledge_instruction}"

    def _build_memory(self, request: TripRequest, mode: str) -> str:
        """生成记忆上下文 section。

        根据 memory_enabled 和 memory_mode 判断是否注入短期记忆、长期情景记忆和用户画像摘要。
        """
        # memory 关闭或 mode=none 时显式写“无”，让 planner 日志和 prompt 都保持一致。
        if not request.memory_enabled or request.memory_mode == "none":
            return "无"

        memory_context = self._get_memory_context(request, mode)
        return memory_context or "无"

    def _get_memory_context(self, request: TripRequest, mode: str) -> str:
        """获取可注入 prompt 的旅行记忆文本。"""
        if self.memory_context_provider:
            return self.memory_context_provider(request, mode)

        from ...memory.travel_memory import get_travel_memory_service

        return get_travel_memory_service().build_memory_context(request, planning_mode=mode)

    def _build_skills(self, skill_guidance: str) -> str:
        """生成 skills section。

        skill_guidance 已经由 selector/composer 选好并拼接好，本函数只负责放入上下文。
        """
        # skills 由 selector/composer 预先生成，这里只负责把文本放进 Skills section。
        return skill_guidance.strip() or "无"

    def _build_output_schema(self) -> str:
        """生成输出格式要求 section。"""
        return "请按系统提示词要求调用必要工具，最终只返回完整 JSON。"
