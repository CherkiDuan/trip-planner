"""向量库管理核心，负责上传、去重、切块、入库、检索、删除和 manifest 维护。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import get_settings
from .loaders import load_knowledge_documents
from .retrieval import RetrievalStrategyConfig, retrieve_with_strategy
from .splitters import choose_chunk_strategy, split_knowledge_documents
from .vector_store_types import KnowledgeBaseError
from ..utils.file_handler import listdir_with_allowed_type, read_text_file
from ..utils.logger import logger
from ..utils.path_tool import get_abs_path


class TravelVectorStoreService:
    """旅行知识库服务。

    这个类负责知识库文件的上传、切块、入库、删除和检索，是 RAG 的底层存储服务。
    启动时只打开当前配置的向量库和 manifest,不扫描源文件目录。
    上传和删除由显式 API 触发。
    """

    SUPPORTED_PROVIDERS = {"chroma", "milvus", "simple"}

    def __init__(self, provider: str | None = None):
        """初始化当前 provider 对应的数据目录、manifest 路径和缓存状态。"""
        # provider 决定本实例读写哪套知识库目录和 manifest，避免 Chroma/Milvus/simple 混用。
        self.settings = get_settings()
        self.provider = self._resolve_provider(provider)
        self.provider_label = self._provider_label(self.provider)
        self.base_data_path = get_abs_path(self.settings.travel_knowledge_path)
        self.data_path = self._resolve_data_path()
        self.persist_path = self._resolve_manifest_directory()
        self.manifest_path = self.persist_path / "manifest.json"
        self.allowed_types = ["txt", "md", "pdf", "csv"]
        self.max_file_size = 5 * 1024 * 1024
        self._lock = threading.Lock()
        self._vector_store = None
        self._retriever = None
        self._vector_store_error = ""
        self._vector_store_initialized = False

        self.data_path.mkdir(parents=True, exist_ok=True)
        self.persist_path.mkdir(parents=True, exist_ok=True)

    @property
    def vector_store_provider(self) -> str:
        """返回当前向量库 provider 名称。"""
        return self.provider

    @property
    def vector_store_available(self) -> bool:
        """返回当前 provider 是否处于可用或可降级状态。"""
        return self.provider == "simple" or self._vector_store is not None or not self._vector_store_error

    @property
    def vector_store_error(self) -> str:
        """返回最近一次向量库初始化或调用错误。"""
        return self._vector_store_error

    @property
    def chroma_available(self) -> bool:
        """兼容前端旧字段：当前 Chroma 是否可用。"""
        return self.provider == "chroma" and self._vector_store is not None

    @property
    def chroma_error(self) -> str:
        """兼容前端旧字段：当前 Chroma 错误信息。"""
        return self._vector_store_error if self.provider == "chroma" else ""

    @classmethod
    def normalize_provider(cls, provider: str | None) -> str | None:
        """校验并标准化外部传入的向量库 provider。"""
        # 对外部传入的 provider 做统一校验，API 层和 RAG 层都复用这一套名字。
        if provider is None:
            return None
        normalized = provider.strip().lower()
        if not normalized:
            return None
        if normalized not in cls.SUPPORTED_PROVIDERS:
            raise KnowledgeBaseError(f"不支持的向量库: {provider}")
        return normalized

    def _resolve_provider(self, explicit_provider: str | None = None) -> str:
        """确定当前实例实际使用哪个 provider。"""
        # provider 优先级：请求显式指定 > 环境变量 > settings > 默认 Chroma/simple。
        if explicit_provider:
            provider = self.normalize_provider(explicit_provider) or "simple"
        elif os.getenv("TRAVEL_KNOWLEDGE_VECTOR_STORE"):
            provider = self.normalize_provider(os.getenv("TRAVEL_KNOWLEDGE_VECTOR_STORE")) or "simple"
        elif not self.settings.travel_knowledge_use_chroma:
            provider = "simple"
        elif getattr(self.settings, "travel_knowledge_vector_store", ""):
            provider = self.normalize_provider(str(self.settings.travel_knowledge_vector_store)) or "simple"
        else:
            provider = "chroma"
        return provider

    def _provider_label(self, provider: str | None = None) -> str:
        """把 provider 名称转换成日志和错误信息里更易读的标签。"""
        provider = provider or self.provider
        return {"chroma": "Chroma", "milvus": "Milvus", "simple": "Simple"}.get(
            provider,
            provider,
        )

    def _resolve_data_path(self) -> Path:
        """计算当前 provider 保存源知识文件的目录。"""
        # 不同 provider 使用独立源文件目录，避免删除或列表操作误碰另一套库。
        if self.provider in {"chroma", "milvus"}:
            return self.base_data_path / self.provider
        return self.base_data_path / "simple"

    def _resolve_manifest_directory(self) -> Path:
        """计算当前 provider 的 manifest 存放目录。"""
        # manifest 记录文件与 chunk id 的关系，是删除知识文件时回收向量的依据。
        if self.provider == "chroma":
            return get_abs_path(self.settings.travel_knowledge_persist_directory)
        if self.provider == "milvus":
            return get_abs_path(self.settings.milvus_manifest_directory)
        return self.base_data_path / "simple_manifest"

    def _init_vector_store(self) -> None:
        """初始化当前 provider 的向量库连接和 retriever。"""
        # 向量库采用懒初始化：只有检索或写入需要时才真正连接后端。
        self._vector_store_initialized = True
        try:
            if self.provider == "chroma":
                self._vector_store = self._create_chroma_store()
            elif self.provider == "milvus":
                self._vector_store = self._create_milvus_store()
            else:
                self._vector_store = None

            self._vector_store_error = ""
            self._refresh_retriever()
            logger.info("[travel-rag]{}向量库初始化成功", self.provider_label)
        except Exception as exc:
            self._vector_store = None
            self._retriever = None
            self._vector_store_error = str(exc)
            logger.warning(
                "[travel-rag]{}初始化失败,使用简单文本检索: {}",
                self.provider_label,
                exc,
            )

    def _create_chroma_store(self):
        """创建 Chroma 向量库实例。"""
        # Chroma 使用本地持久化目录，适合默认单机开发场景。
        from langchain_chroma import Chroma
        from ..model.factory import get_embedding_model

        return Chroma(
            collection_name=self.settings.travel_knowledge_collection,
            embedding_function=get_embedding_model(),
            persist_directory=str(self.persist_path),
        )

    def _create_milvus_store(self):
        """创建 Milvus 向量库实例。"""
        # Milvus 需要同时配置 LangChain wrapper 和 PyMilvus ORM 连接。
        from langchain_milvus import Milvus
        from pymilvus import MilvusClient, connections
        from ..model.factory import get_embedding_model

        connection_args = {"uri": self.settings.milvus_uri}
        if self.settings.milvus_token:
            connection_args["token"] = self.settings.milvus_token
        if self.settings.milvus_db_name:
            connection_args["db_name"] = self.settings.milvus_db_name

        kwargs: dict[str, Any] = {
            "collection_name": self.settings.milvus_collection,
            "embedding_function": get_embedding_model(),
            "connection_args": connection_args,
            "consistency_level": self.settings.milvus_consistency_level,
            "auto_id": False,
        }

        client = MilvusClient(**connection_args)
        connections.connect(alias=client._using, **connection_args)

        vector_store = Milvus(**kwargs)
        # langchain-milvus uses MilvusClient first, then PyMilvus ORM Collection
        # for some operations. Connect the ORM alias explicitly for Windows/local
        # Milvus Server compatibility.
        if vector_store.alias != client._using:
            connections.connect(alias=vector_store.alias, **connection_args)
        return vector_store

    def _refresh_retriever(self) -> None:
        """根据当前向量库实例刷新 LangChain retriever。"""
        # retriever 是 LangChain 检索接口，top_k 由配置集中控制。
        if self._vector_store:
            self._retriever = self._vector_store.as_retriever(
                search_kwargs={"k": self.settings.travel_knowledge_top_k}
            )
        else:
            self._retriever = None

    def _ensure_vector_store(self):
        """确保写入/删除操作所需的向量库已经初始化。"""
        # 写入/删除向量前必须确认后端可用；simple provider 不需要真实向量库。
        if self.provider == "simple":
            return None

        if not getattr(self, "_vector_store_initialized", False) or not self._vector_store:
            self._init_vector_store()
        if not self._vector_store:
            reason = self._vector_store_error or "未知错误"
            raise KnowledgeBaseError(f"{self.provider_label}不可用,无法写入向量库: {reason}")
        return self._vector_store

    def _load_manifest(self) -> dict[str, Any]:
        """读取知识库 manifest。"""
        # manifest 可能被手动改坏，因此读取失败时回到空 manifest 而不是让服务崩溃。
        if not self.manifest_path.exists():
            return {"version": 1, "provider": self.provider, "files": {}}
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {"version": 1, "provider": self.provider, "files": {}}
            data.setdefault("version", 1)
            data.setdefault("provider", self.provider)
            data.setdefault("files", {})
            return data
        except Exception:
            logger.opt(exception=True).warning("[travel-rag]manifest读取失败,将使用空manifest")
            return {"version": 1, "provider": self.provider, "files": {}}

    def _save_manifest(self, manifest: dict[str, Any]) -> None:
        """保存知识库 manifest。"""
        # 每次写回都同步当前 provider，方便前端列表展示和后续排查。
        self.persist_path.mkdir(parents=True, exist_ok=True)
        manifest["provider"] = self.provider
        self.manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _manifest_files(self) -> dict[str, dict[str, Any]]:
        """返回 manifest 中的 files 字段。"""
        manifest = self._load_manifest()
        files = manifest.get("files", {})
        return files if isinstance(files, dict) else {}

    def _safe_filename(self, filename: str) -> str:
        """把上传文件名清洗成适合本地保存的安全文件名。"""
        raw_name = Path(filename).name
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", raw_name).strip(". ")
        return name or "knowledge.txt"

    def _relative_source_path(self, path: Path) -> str:
        """把源文件绝对路径转换成相对 backend 的路径。"""
        try:
            return str(path.relative_to(get_abs_path(""))).replace("\\", "/")
        except Exception:
            return str(path).replace("\\", "/")

    def _resolve_source_path(self, source_path: str) -> Path:
        """把 manifest 中记录的源文件路径解析回本地 Path，并校验目录边界。"""
        path = get_abs_path(source_path)
        try:
            path.relative_to(self.data_path)
            return path
        except Exception:
            pass

        # 兼容旧版 Chroma: 源文件曾直接保存在 data/travel_knowledge 下。
        try:
            path.relative_to(self.base_data_path)
            return path
        except Exception:
            raise KnowledgeBaseError("知识文件源路径不在允许目录内")

    def _file_md5(self, content: bytes) -> str:
        """计算上传内容的 MD5，用作知识文件 ID。"""
        return hashlib.md5(content).hexdigest()

    def _split_documents(self, documents, filename: str):
        """按文件类型和配置选择策略，并切分待入库文档。"""
        # 切块策略根据文件类型自动选择，也允许 settings 显式覆盖。
        explicit_strategy = getattr(self.settings, "travel_knowledge_chunk_strategy", "") or None
        strategy = choose_chunk_strategy(filename, explicit_strategy=explicit_strategy)
        return split_knowledge_documents(
            documents,
            strategy=strategy,
            chunk_size=self.settings.travel_knowledge_chunk_size,
            chunk_overlap=self.settings.travel_knowledge_chunk_overlap,
        )

    def upload_file(self, filename: str, content: bytes) -> dict[str, Any]:
        """上传知识文件并写入当前 provider 的知识库。

        该函数负责文件校验、去重、落盘、文档加载、chunk 切分、向量入库和 manifest 更新。
        """
        # 上传链路顺序：校验 -> 保存源文件 -> 加载/切块 -> 写向量库 -> 写 manifest。
        if not content:
            raise KnowledgeBaseError("上传文件为空")
        if len(content) > self.max_file_size:
            raise KnowledgeBaseError("单个知识文件不能超过5MB")

        safe_name = self._safe_filename(filename)
        suffix = Path(safe_name).suffix.lower()
        if suffix.lstrip(".") not in self.allowed_types:
            raise KnowledgeBaseError("仅支持上传 .txt、.md、.pdf 或 .csv 文件")

        file_md5 = self._file_md5(content)

        with self._lock:
            manifest = self._load_manifest()
            files = manifest.setdefault("files", {})
            if file_md5 in files:
                existing = files[file_md5]
                return {
                    "success": True,
                    "duplicated": True,
                    "message": "文件已存在,已跳过重复入库",
                    "file": existing,
                }

            vector_store = self._ensure_vector_store()
            stored_name = f"{file_md5[:12]}_{safe_name}"
            target_path = self.data_path / stored_name
            target_path.write_bytes(content)

            source_path = self._relative_source_path(target_path)
            base_metadata = {
                "file_id": file_md5,
                "source_name": safe_name,
                "source_path": source_path,
                "file_md5": file_md5,
                "vector_store_provider": self.provider,
            }
            try:
                documents = load_knowledge_documents(safe_name, content, base_metadata)
                chunks = self._split_documents(documents, safe_name)
            except Exception:
                # 加载或切块失败时删除刚落盘的源文件，避免留下不可见垃圾文件。
                target_path.unlink(missing_ok=True)
                raise
            if not chunks:
                target_path.unlink(missing_ok=True)
                raise KnowledgeBaseError("文件没有可入库的文本内容")

            chunk_ids = []
            for index, chunk in enumerate(chunks):
                chunk_id = f"{file_md5}:{index}"
                chunk.metadata.update({"chunk_index": index})
                chunk_ids.append(chunk_id)

            try:
                if vector_store is not None:
                    vector_store.add_documents(chunks, ids=chunk_ids)
                    if hasattr(vector_store, "persist"):
                        vector_store.persist()
            except Exception:
                # 向量写入失败时回滚源文件和已写入的 chunk，保持 manifest 与库尽量一致。
                target_path.unlink(missing_ok=True)
                try:
                    vector_store.delete(ids=chunk_ids)
                except Exception:
                    pass
                raise

            record = {
                "file_id": file_md5,
                "filename": safe_name,
                "stored_filename": stored_name,
                "source_path": source_path,
                "file_md5": file_md5,
                "file_size": len(content),
                "chunk_count": len(chunk_ids),
                "chunk_ids": chunk_ids,
                "vector_store_provider": self.provider,
                "created_at": datetime.now().isoformat(timespec="seconds"),
            }
            files[file_md5] = record
            self._save_manifest(manifest)
            self._refresh_retriever()

            return {
                "success": True,
                "duplicated": False,
                "message": "知识文件上传并入库成功",
                "file": record,
            }

    def list_files(self) -> list[dict[str, Any]]:
        """列出已经成功入库的知识文件。"""
        # 列表只读 manifest，不扫描目录；这样前端展示的是“已入库”的文件。
        files = self._manifest_files()
        return sorted(files.values(), key=lambda item: item.get("created_at", ""), reverse=True)

    def delete_file(self, file_id: str) -> dict[str, Any]:
        """删除一个知识文件及其对应的向量 chunk。"""
        # 删除时先删向量 chunk，再删源文件，最后更新 manifest。
        with self._lock:
            manifest = self._load_manifest()
            files = manifest.setdefault("files", {})
            record = files.get(file_id)
            if not record:
                raise KnowledgeBaseError("知识文件不存在")

            if record.get("chunk_ids"):
                vector_store = self._ensure_vector_store()
                if vector_store is not None:
                    vector_store.delete(ids=record["chunk_ids"])
                    if hasattr(vector_store, "persist"):
                        vector_store.persist()

            source_path = self._resolve_source_path(record.get("source_path", ""))
            try:
                source_path.unlink(missing_ok=True)
            except Exception:
                logger.opt(exception=True).warning("[travel-rag]跳过异常源文件删除: {}", source_path)

            files.pop(file_id, None)
            self._save_manifest(manifest)
            self._refresh_retriever()
            return {"success": True, "message": "知识文件已删除", "file_id": file_id}

    def search(
        self,
        query: str,
        retrieval_config: RetrievalStrategyConfig | None = None,
    ) -> list[dict]:
        """检索旅行知识片段。

        优先使用当前 provider 的向量检索；当向量库不可用、未初始化或无命中时，
        会降级到 simple 文本检索。
        """
        strategy = retrieval_config.strategy if retrieval_config else "dense_default"
        if self.provider != "simple" and self._manifest_files():
            try:
                logger.info(
                    "[rag] event=vector_init_start provider={} strategy={}",
                    self.provider,
                    strategy,
                )
                self._ensure_vector_store()
            except Exception as exc:
                logger.warning(
                    "[rag] event=vector_init_failed provider={} strategy={} simple_fallback=True "
                    "error_type={} error={}",
                    self.provider,
                    strategy,
                    type(exc).__name__,
                    str(exc).replace("\n", " ")[:300],
                )

        if self._retriever and self._manifest_files():
            try:
                logger.info(
                    "[rag] event=vector_search provider={} strategy={} retriever=vector simple_fallback=False",
                    self.provider,
                    strategy,
                )
                docs = retrieve_with_strategy(self._retriever, query, retrieval_config)
                logger.info(
                    "[rag] event=vector_search_result provider={} strategy={} retriever=vector "
                    "docs={} simple_fallback=False",
                    self.provider,
                    strategy,
                    len(docs),
                )
                if docs:
                    return [
                        {"content": doc.page_content, "metadata": doc.metadata}
                        for doc in docs
                    ]
            except Exception as exc:
                logger.warning(
                    "[rag] event=vector_search_failed provider={} strategy={} simple_fallback=True "
                    "error_type={} error={}",
                    self.provider,
                    strategy,
                    type(exc).__name__,
                    str(exc).replace("\n", " ")[:300],
                )

        simple_results = self._simple_search(query)
        logger.info(
            "[rag] event=vector_search_result provider={} strategy={} retriever=simple docs={} "
            "simple_fallback={}",
            self.provider,
            strategy,
            len(simple_results),
            self.provider != "simple",
        )
        return simple_results

    def _simple_search(self, query: str) -> list[dict]:
        """执行不依赖 embedding 的简单文本检索。"""
        # simple provider/fallback 是轻量关键词匹配，不依赖 embedding，保证知识库基础可用。
        keywords = [word for word in query.replace(",", " ").replace("，", " ").split() if word]
        files = listdir_with_allowed_type(self.data_path, self.allowed_types)
        scored: list[tuple[int, Path, str]] = []

        for path in files:
            text = read_text_file(path)
            score = sum(text.count(keyword) for keyword in keywords)
            if score == 0 and query:
                score = 1 if any(char in text for char in query[:20]) else 0
            if score:
                scored.append((score, path, text))

        scored.sort(key=lambda item: item[0], reverse=True)
        return [
            {
                "content": text[:1200],
                "metadata": {
                    "source": str(path),
                    "score": score,
                    "retriever": "simple",
                    "vector_store_provider": self.provider,
                },
            }
            for score, path, text in scored[: self.settings.travel_knowledge_top_k]
        ]
