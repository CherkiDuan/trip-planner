"""检索策略抽象。
实现 dense、MQE、HyDE 等检索策略。
不管使用什么策略，本质都是调用 vector_store.retriever.invoke(query),
只不过装进去的query不同，MQE 调多次每次一个近义query，HyDE的query是文档形式。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol

from ..vector_store_types import KnowledgeBaseError


SUPPORTED_RETRIEVAL_STRATEGIES = {"dense_default", "mqe", "hyde"}


class RetrieverProtocol(Protocol):
    """策略层依赖的最小 retriever 协议。

    只要对象提供 invoke(query) 方法，就可以被 dense/MQE/HyDE 策略复用。
    """

    def invoke(self, query: str):
        ...

#QueryGenerator和HydeGenerator这两个生成函数，在rag_service.py中由_generate_mqe_queries函数和_generate_hypothetical_document函数实现。
#函数中组装chain链来调用一个其他的对话模型来生成多查询或虚拟文档。
QueryGenerator = Callable[[str], list[str]]
HydeGenerator = Callable[[str], str]


@dataclass
class RetrievalStrategyConfig:
    """一次 RAG 检索所需的策略配置。

    TravelRagService 会根据 settings 构造这个对象，再交给 retrieve_with_strategy 执行。
    """

    strategy: str = "dense_default"
    mqe_query_count: int = 3
    hyde_enabled: bool = False
    query_generator: QueryGenerator | None = None
    hyde_generator: HydeGenerator | None = None


def normalize_retrieval_strategy(strategy: str | None) -> str:
    """规范化并校验检索策略名称。"""
    # 将配置或请求中的策略名收敛到固定集合，避免各模块命名漂移。
    normalized = (strategy or "dense_default").strip().lower()
    if not normalized:
        return "dense_default"
    if normalized not in SUPPORTED_RETRIEVAL_STRATEGIES:
        raise KnowledgeBaseError(f"不支持的检索策略: {strategy}")
    return normalized


def retrieve_with_strategy(
    retriever: RetrieverProtocol,
    query: str,
    config: RetrievalStrategyConfig | None = None,
):
    """按指定策略执行检索。

    dense_default 直接调用 retriever；MQE 会多 query 合并结果；HyDE 会用假想文档检索。
    """
    # 策略层只决定“怎么问 retriever”，不关心底层是 Chroma、Milvus 还是 simple。
    config = config or RetrievalStrategyConfig()
    strategy = normalize_retrieval_strategy(config.strategy)

    if strategy == "mqe":
        return _retrieve_mqe(retriever, query, config)
    if strategy == "hyde":
        return _retrieve_hyde(retriever, query, config)
    return retriever.invoke(query)


def _retrieve_mqe(retriever: RetrieverProtocol, query: str, config: RetrievalStrategyConfig):
    """执行 MQE 多查询扩展检索。"""
    # MQE 会用多个改写 query 检索，并用 doc key 去重，减少重复片段进入上下文。
    try:
        queries = [query]
        if config.query_generator:
            generated = config.query_generator(query)
            queries.extend(item for item in generated if item and item not in queries)
        queries = queries[: max(1, min(config.mqe_query_count, 3))]
        docs = []
        seen = set()
        for item in queries:
            for doc in retriever.invoke(item):
                key = _doc_key(doc)
                if key in seen:
                    continue
                seen.add(key)
                docs.append(doc)
        return docs
    except Exception:
        return retriever.invoke(query)


def _retrieve_hyde(retriever: RetrieverProtocol, query: str, config: RetrievalStrategyConfig):
    """执行 HyDE 假想文档检索。"""
    # HyDE 使用假想文档作为检索 query；关闭或失败时保持原始 query 行为。
    if not config.hyde_enabled:
        return retriever.invoke(query)

    try:
        hypothetical_doc = config.hyde_generator(query) if config.hyde_generator else ""
        retrieval_query = hypothetical_doc or query
        return retriever.invoke(retrieval_query)
    except Exception:
        return retriever.invoke(query)


def _doc_key(doc) -> str:
    """为检索文档生成去重 key。"""
    # 用来源、chunk 标记和内容前缀构造稳定去重 key。
    metadata = getattr(doc, "metadata", {}) or {}
    source = metadata.get("source_path") or metadata.get("source") or ""
    chunk = metadata.get("chunk_index") or metadata.get("csv_row_index") or ""
    content = getattr(doc, "page_content", "")
    return f"{source}:{chunk}:{content[:80]}"
