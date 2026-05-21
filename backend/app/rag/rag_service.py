"""旅行知识总结服务。
RAG 检索和摘要入口，负责检索知识库并用 LLM 摘要成旅行建议。"""

from __future__ import annotations

from contextvars import ContextVar

from ..config import get_settings
from ..utils.logger import logger
from ..utils.prompt_loader import load_rag_prompt
from .retrieval import RetrievalStrategyConfig, normalize_retrieval_strategy
from .vector_store import TravelVectorStoreService


_rag_services: dict[str, "TravelRagService"] = {}
_current_rag_provider: ContextVar[str | None] = ContextVar(
    "current_travel_rag_provider",
    default=None,
)


class TravelRagService:
    """旅行知识检索与总结服务。

    它是 Agent 的 travel_knowledge_search 工具背后的服务：先从知识库检索相关片段，
    再把片段压缩成适合注入旅行规划的知识摘要。
    """

    def __init__(self, provider: str | None = None):
        """初始化指定 provider 的 RAG 服务。"""
        # RAG 服务只负责“检索 + 摘要”，实际向量库读写由 TravelVectorStoreService 承担。
        self.vector_store = TravelVectorStoreService(provider=provider)
        self.settings = getattr(self.vector_store, "settings", get_settings())

    def search(self, query: str) -> str:
        """根据用户问题检索知识库并返回摘要文本。

        该函数会按配置选择 dense_default、MQE 或 HyDE 策略。
        检索得到相关文档内容后，构建一个chain，将得到的知识内容用链进行摘要，摘要会作为 ToolMessage 进入 Agent 消息历史。
        """
        retrieval_config = self._retrieval_config()
        provider = self.vector_store.vector_store_provider
        logger.info(
            "[rag] event=search_start knowledge_enabled={} provider={} strategy={} "
            "mqe_enabled={} hyde_enabled={} query_chars={}",
            getattr(self.settings, "travel_knowledge_enabled", True),
            provider,
            retrieval_config.strategy,
            retrieval_config.strategy == "mqe",
            retrieval_config.strategy == "hyde" and retrieval_config.hyde_enabled,
            len(query or ""),
        )

        # rag检索得到的内容不是文本字符串，而是类似document对象的list[dict]。
        docs = self.vector_store.search(query, retrieval_config=retrieval_config)
        logger.info(
            "[rag] event=search_docs provider={} strategy={} docs={}",
            provider,
            retrieval_config.strategy,
            len(docs),
        )
        if not docs:
            logger.info(
                "[rag] event=summary provider={} strategy={} docs={} summary_non_empty={}",
                provider,
                retrieval_config.strategy,
                0,
                False,
            )
            return "暂无可用旅行知识参考"

        context = "\n".join(
            f"【参考资料{i + 1}】{doc['content']} | 元数据:{doc['metadata']}"
            for i, doc in enumerate(docs)
        )

        try:
            # 检索命中的片段不直接塞给 planner，而是先让模型压缩成旅行知识摘要。
            from langchain_core.output_parsers import StrOutputParser
            from langchain_core.prompts import PromptTemplate
            from ..model.factory import get_chat_model

            chain = PromptTemplate.from_template(load_rag_prompt()) | get_chat_model() | StrOutputParser()
            summary = chain.invoke({"input": query, "context": context})
            logger.info(
                "[rag] event=summary provider={} strategy={} docs={} summary_non_empty={}",
                provider,
                retrieval_config.strategy,
                len(docs),
                bool(str(summary).strip()),
            )
            return summary
        except Exception as exc:
            # 摘要模型失败时仍返回截断后的原始上下文，避免知识库故障阻断主规划链路。
            fallback_summary = context[:2000]
            logger.warning(
                "[rag] event=summary_failed provider={} strategy={} docs={} "
                "summary_non_empty={} error_type={} error={}",
                provider,
                retrieval_config.strategy,
                len(docs),
                bool(fallback_summary.strip()),
                type(exc).__name__,
                str(exc).replace("\n", " ")[:300],
            )
            return fallback_summary

    def _retrieval_config(self) -> RetrievalStrategyConfig:
        """把 settings 中的 RAG 配置整理成检索策略对象。"""
        # 将 settings 中的字符串配置收敛成检索策略对象，MQE/HyDE 的生成器也在这里挂入。
        strategy = normalize_retrieval_strategy(
            getattr(self.settings, "travel_knowledge_retrieval_strategy", "dense_default")
        )
        return RetrievalStrategyConfig(
            strategy=strategy,
            mqe_query_count=getattr(self.settings, "travel_knowledge_mqe_query_count", 3),
            hyde_enabled=getattr(self.settings, "travel_knowledge_hyde_enabled", False),
            query_generator=self._generate_mqe_queries if strategy == "mqe" else None,
            hyde_generator=self._generate_hypothetical_document if strategy == "hyde" else None,
        )

    def _generate_mqe_queries(self, query: str) -> list[str]:
        """为 MQE 策略生成多个短检索 query。
            使用chain链调用对话模型来生成的，不是用我们智能体中的对话模型生成的。
        """
        # MQE 用模型把用户问题改写成少量短 query，再由策略层合并去重检索结果。
        try:
            from langchain_core.output_parsers import StrOutputParser
            from langchain_core.prompts import PromptTemplate
            from ..model.factory import get_chat_model

            prompt = PromptTemplate.from_template(
                "请为旅行知识库检索改写用户问题,最多输出{count}条中文短查询,每行一条,不要编号。\n用户问题:{query}"
            )
            chain = prompt | get_chat_model() | StrOutputParser()
            result = chain.invoke({
                "query": query,
                "count": min(getattr(self.settings, "travel_knowledge_mqe_query_count", 3), 3),
            })
            queries = [line.strip("- 1234567890.、 \t") for line in result.splitlines() if line.strip()]
            logger.info("[rag] event=mqe_generated count={}", len(queries))
            return queries
        except Exception as exc:
            logger.warning(
                "[rag] event=mqe_failed error_type={} error={}",
                type(exc).__name__,
                str(exc).replace("\n", " ")[:300],
            )
            return []

    def _generate_hypothetical_document(self, query: str) -> str:
        """为 HyDE 策略生成一段假想知识库文档。"""
        # HyDE 先生成一段“可能出现在知识库里的答案文本”，再用它作为检索 query。
        try:
            from langchain_core.output_parsers import StrOutputParser
            from langchain_core.prompts import PromptTemplate
            from ..model.factory import get_chat_model

            prompt = PromptTemplate.from_template(
                "请根据旅行问题写一段可能出现在知识库中的简短参考资料,只用于检索增强,不要输出解释。\n旅行问题:{query}"
            )
            chain = prompt | get_chat_model() | StrOutputParser()
            hypothetical_doc = chain.invoke({"query": query})
            logger.info("[rag] event=hyde_generated non_empty={}", bool(str(hypothetical_doc).strip()))
            return hypothetical_doc
        except Exception as exc:
            logger.warning(
                "[rag] event=hyde_failed error_type={} error={}",
                type(exc).__name__,
                str(exc).replace("\n", " ")[:300],
            )
            return ""


def set_current_rag_provider(provider: str | None):
    """设置当前请求使用的 RAG provider,返回 contextvars token。"""
    # provider 是请求级状态，用 ContextVar 避免不同并发请求互相污染。
    normalized = TravelVectorStoreService.normalize_provider(provider)
    return _current_rag_provider.set(normalized)


def reset_current_rag_provider(token) -> None:
    """恢复当前请求的 RAG provider。

    planner 在一次 Agent 调用结束后会调用它，避免 provider 状态泄漏到下一次请求。
    """
    _current_rag_provider.reset(token)


def get_current_rag_provider() -> str | None:
    """获取当前请求使用的 RAG provider。

    travel_knowledge_search 工具通过它知道本轮应该使用 Chroma、Milvus 还是 simple。
    """
    return _current_rag_provider.get()


def get_travel_rag_service(provider: str | None = None) -> TravelRagService:
    """获取指定 provider 的旅行知识服务单例。"""
    # 每个 provider 维护一个服务实例；未显式指定时复用默认配置对应的实例。
    normalized = TravelVectorStoreService.normalize_provider(provider)
    default_key = "__default__"

    if normalized and normalized in _rag_services:
        return _rag_services[normalized]
    if not normalized and default_key in _rag_services:
        return _rag_services[default_key]

    service = TravelRagService(provider=normalized)
    provider_key = service.vector_store.vector_store_provider
    _rag_services.setdefault(provider_key, service)
    if not normalized:
        _rag_services[default_key] = _rag_services[provider_key]
    return _rag_services[provider_key]
