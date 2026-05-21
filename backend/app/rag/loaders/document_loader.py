"""知识库文档加载器。
加载 txt/md/pdf/csv 文档。
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

try:
    from langchain_core.documents import Document
except Exception:
    from dataclasses import dataclass, field

    @dataclass
    class Document:
        page_content: str
        metadata: dict[str, Any] = field(default_factory=dict)

from ..vector_store_types import KnowledgeBaseError


class TravelKnowledgeLoader:
    """按文件类型加载知识库文档。"""

    supported_types = {"txt", "md", "pdf", "csv"}

    def load(self, filename: str, content: bytes, metadata: dict[str, Any]) -> list[Document]:
        # 上传接口传入的是 bytes，这里按后缀分派到对应 loader，并统一附加 metadata。
        suffix = Path(filename).suffix.lower().lstrip(".")
        if suffix not in self.supported_types:
            raise KnowledgeBaseError("仅支持上传 .txt、.md、.pdf 或 .csv 文件")

        if suffix in {"txt", "md"}:
            return self._load_text(content, metadata)
        if suffix == "pdf":
            return self._load_pdf(filename, content, metadata)
        if suffix == "csv":
            return self._load_csv(filename, content, metadata)

        raise KnowledgeBaseError(f"不支持的知识文件类型: .{suffix}")

    def _load_text(self, content: bytes, metadata: dict[str, Any]) -> list[Document]:
        # txt/md 直接按 UTF-8 解码，保持最轻量的加载路径。
        # 我们没有采用黑马中学习的TextLoader，而是自己解码封装为Document对象。
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise KnowledgeBaseError("知识文件必须使用UTF-8编码") from exc
        return [Document(page_content=text, metadata=dict(metadata))]

    def _load_pdf(self, filename: str, content: bytes, metadata: dict[str, Any]) -> list[Document]:
        # PyPDFLoader 需要文件路径，因此先写入临时文件，加载后立即删除。
        try:
            from langchain_community.document_loaders import PyPDFLoader
        except Exception as exc:
            raise KnowledgeBaseError(f"PDF loader依赖不可用: {exc}") from exc

        with tempfile.NamedTemporaryFile(suffix=Path(filename).suffix, delete=False) as tmp:
            tmp.write(content)
            tmp_path = Path(tmp.name)

        try:
            docs = PyPDFLoader(str(tmp_path)).load()
        finally:
            tmp_path.unlink(missing_ok=True)

        return self._merge_metadata(docs, metadata)

    def _load_csv(self, filename: str, content: bytes, metadata: dict[str, Any]) -> list[Document]:
        # CSVLoader 会按行生成 Document，后续 csv_row_aware 策略会保留行粒度。
        try:
            from langchain_community.document_loaders import CSVLoader
        except Exception as exc:
            raise KnowledgeBaseError(f"CSV loader依赖不可用: {exc}") from exc

        with tempfile.NamedTemporaryFile(suffix=Path(filename).suffix, delete=False, mode="wb") as tmp:
            tmp.write(content)
            tmp_path = Path(tmp.name)

        try:
            docs = CSVLoader(file_path=str(tmp_path), encoding="utf-8").load()
        except UnicodeDecodeError as exc:
            raise KnowledgeBaseError("CSV知识文件必须使用UTF-8编码") from exc
        finally:
            tmp_path.unlink(missing_ok=True)

        return self._merge_metadata(docs, metadata)

    def _merge_metadata(self, docs: list[Document], metadata: dict[str, Any]) -> list[Document]:
        # 所有 loader 产出的 Document 都补齐来源、file_id、provider 等统一元数据。
        for doc in docs:
            doc.metadata.update(metadata)
        return docs


def load_knowledge_documents(filename: str, content: bytes, metadata: dict[str, Any]) -> list[Document]:
    """加载知识库文档。"""
    return TravelKnowledgeLoader().load(filename, content, metadata)
