"""LangChain 模型工厂。
统一创建并初始化 LLM 和 Embedding。说明模型接入方式。
"""

import os
from functools import lru_cache
from typing import Any

from ..config import get_settings


@lru_cache(maxsize=1)
def get_chat_model() -> Any:
    """创建旅行规划和 RAG 摘要使用的 LangChain ChatModel。

    planner、RAG MQE/HyDE、知识摘要等模型调用都通过这个工厂获取聊天模型。
    """
    # 模型对象创建成本较高，用 lru_cache 做进程内单例。
    try:
        from langchain_openai import ChatOpenAI
    except ImportError as exc:
        raise RuntimeError("未安装 langchain-openai,请先安装后端依赖") from exc

    settings = get_settings()
    # 环境变量优先于 .env/settings，便于本地临时切换模型或代理地址。
    api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or settings.openai_api_key
    base_url = os.getenv("LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or settings.openai_base_url
    model = os.getenv("LLM_MODEL_ID") or os.getenv("OPENAI_MODEL") or settings.openai_model
    timeout = float(os.getenv("LLM_TIMEOUT", "60"))

    if not api_key:
        raise RuntimeError("LLM_API_KEY或OPENAI_API_KEY未配置,无法初始化LangChain模型")

    return ChatOpenAI(
        model=model,
        api_key=api_key,
        base_url=base_url,
        timeout=timeout,
        temperature=0.3,
    )


@lru_cache(maxsize=1)
def get_embedding_model() -> Any:
    """创建知识库向量化使用的 Embedding 模型。

    Chroma/Milvus 入库和向量检索会通过这个工厂获取 embedding function。
    """
    # Embedding 主要给 Chroma/Milvus 入库和检索使用，同样按进程缓存。
    try:
        from langchain_community.embeddings import DashScopeEmbeddings
    except ImportError as exc:
        raise RuntimeError("未安装 langchain-community 或 dashscope,请先安装后端依赖") from exc

    settings = get_settings()
    # 兼容多种常见环境变量名，降低本地和部署环境的配置差异。
    api_key = os.getenv("EMBEDDING_API_KEY") or os.getenv("DASHSCOPE_API_KEY") or os.getenv("LLM_API_KEY") or settings.openai_api_key
    model = os.getenv("EMBEDDING_MODEL_ID") or settings.embedding_model_id

    if not api_key:
        raise RuntimeError("EMBEDDING_API_KEY、DASHSCOPE_API_KEY或LLM_API_KEY未配置,无法初始化DashScope Embedding模型")

    return DashScopeEmbeddings(
        model=model,
        dashscope_api_key=api_key,
    )
