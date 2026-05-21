"""
配置管理模块
它做了 5 件事：
加载 .env 环境变量
定义一个 Settings 配置类
创建一个全局配置对象 settings
提供 get_settings() 给别的模块取配置
提供 validate_config() 和 print_config() 用来校验和打印配置
"""

import os
from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict
from dotenv import load_dotenv

# 加载环境变量
# 首先尝试加载当前目录的.env
load_dotenv()

# 然后尝试加载HelloAgents的.env(如果存在)
helloagents_env = Path(__file__).parent.parent.parent.parent / "HelloAgents" / ".env"
if helloagents_env.exists():
    load_dotenv(helloagents_env, override=False)  # 不覆盖已有的环境变量


class Settings(BaseSettings):
    """
    应用配置
    作用是把各种配置项统一定义出来，比如：应用名 app_name，服务器 host 和 port，API key 等等。
    这些字段都有默认值，但如果环境变量里有对应值，就会覆盖默认值（这是pydantic的BaseSettings类的功能）。
    """

    # 应用基本配置
    app_name: str = "HelloAgents智能旅行助手"
    app_version: str = "1.0.0"
    debug: bool = False

    # 服务器配置
    host: str = "0.0.0.0"
    port: int = 8000

    # CORS配置 - 使用字符串,在代码中分割
    cors_origins: str = "http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173,http://127.0.0.1:3000"

    # 高德地图API配置
    amap_api_key: str = ""

    # Unsplash API配置
    unsplash_access_key: str = ""
    unsplash_secret_key: str = ""

    # LLM配置 (从环境变量读取,由HelloAgents管理)
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4"

    # 日志配置
    log_level: str = "INFO"

    # Agent配置
    agent_framework: str = "langchain"
    planning_mode: str = "default"

    # 旅行知识库配置
    travel_knowledge_enabled: bool = True
    travel_knowledge_vector_store: str = "chroma"
    travel_knowledge_use_chroma: bool = True
    travel_knowledge_path: str = "data/travel_knowledge"
    travel_knowledge_collection: str = "travel_knowledge"
    travel_knowledge_persist_directory: str = "chroma_db/travel_knowledge"
    travel_knowledge_top_k: int = 3
    travel_knowledge_chunk_size: int = 600
    travel_knowledge_chunk_overlap: int = 80
    travel_knowledge_retrieval_strategy: str = "dense_default"
    travel_knowledge_mqe_query_count: int = 3
    travel_knowledge_hyde_enabled: bool = False
    travel_knowledge_chunk_strategy: str = ""

    # Milvus向量库配置
    milvus_uri: str = "http://localhost:19530"
    milvus_token: str = ""
    milvus_collection: str = "travel_knowledge"
    milvus_db_name: str = ""
    milvus_consistency_level: str = "Session"
    milvus_manifest_directory: str = "milvus_db/travel_knowledge"

    # 本地旅行记忆配置
    travel_memory_enabled: bool = True
    travel_memory_db_path: str = "memory/travel_memory.sqlite3"

    # Embedding配置,默认使用DashScope OpenAI-compatible接口
    embedding_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    embedding_model_id: str = "text-embedding-v4"

    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",  # 忽略额外的环境变量
    )

    def get_cors_origins_list(self) -> List[str]:
        """获取CORS origins列表"""
        return [origin.strip() for origin in self.cors_origins.split(',')]


# 创建全局配置实例
settings = Settings()


def get_settings() -> Settings:
    """获取配置实例"""
    # 项目中统一通过这个函数读取配置，避免到处直接实例化 Settings。
    return settings


# 验证必要的配置
def validate_config():
    """验证配置是否完整"""
    # 启动前只强校验地图 API key；LLM 允许警告，因为部分接口/测试不一定会调用模型。
    errors = []
    warnings = []

    if not settings.amap_api_key:
        errors.append("AMAP_API_KEY未配置")

    # HelloAgentsLLM会自动从LLM_API_KEY读取,不强制要求OPENAI_API_KEY
    llm_api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not llm_api_key:
        warnings.append("LLM_API_KEY或OPENAI_API_KEY未配置,LLM功能可能无法使用")

    if errors:
        error_msg = "配置错误:\n" + "\n".join(f"  - {e}" for e in errors)
        raise ValueError(error_msg)

    if warnings:
        print("\n⚠️  配置警告:")
        for w in warnings:
            print(f"  - {w}")

    return True


# 打印配置信息(用于调试)
def print_config():
    """打印当前配置(隐藏敏感信息)"""
    # 调试输出只展示“是否已配置”，不打印真实 API key。
    print(f"应用名称: {settings.app_name}")
    print(f"版本: {settings.app_version}")
    print(f"服务器: {settings.host}:{settings.port}")
    print(f"高德地图API Key: {'已配置' if settings.amap_api_key else '未配置'}")

    # 检查LLM配置
    llm_api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    llm_base_url = os.getenv("LLM_BASE_URL") or settings.openai_base_url
    llm_model = os.getenv("LLM_MODEL_ID") or settings.openai_model

    print(f"LLM API Key: {'已配置' if llm_api_key else '未配置'}")
    print(f"LLM Base URL: {llm_base_url}")
    print(f"LLM Model: {llm_model}")
    print(f"Agent框架: {settings.agent_framework}")
    print(f"旅行知识库: {'启用' if settings.travel_knowledge_enabled else '关闭'}")
    print(f"旅行知识库向量库: {settings.travel_knowledge_vector_store}")
    print(f"旅行记忆: {'启用' if settings.travel_memory_enabled else '关闭'}")
    print(f"日志级别: {settings.log_level}")
