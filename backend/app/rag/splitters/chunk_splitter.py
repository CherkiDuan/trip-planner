"""知识库文档切块策略。
分块有md分块，csv分块，和默认的recursive分块。
而加载器文件中的加载器，由md/txt加载器，pdf加载器，csv加载器"""

from __future__ import annotations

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

try:
    from langchain_text_splitters import RecursiveCharacterTextSplitter
except Exception:
    RecursiveCharacterTextSplitter = None

from ..vector_store_types import KnowledgeBaseError


SUPPORTED_CHUNK_STRATEGIES = {"recursive", "markdown_title_aware", "csv_row_aware"}


def choose_chunk_strategy(filename: str, explicit_strategy: str | None = None) -> str:
    """根据文件类型选择简单明确的默认切块策略。"""
    if explicit_strategy:
        strategy = explicit_strategy.strip().lower()
        if strategy not in SUPPORTED_CHUNK_STRATEGIES:
            raise KnowledgeBaseError(f"不支持的chunk策略: {explicit_strategy}")
        return strategy

    suffix = Path(filename).suffix.lower()
    if suffix == ".md":
        return "markdown_title_aware"
    if suffix == ".csv":
        return "csv_row_aware"
    return "recursive"


class TravelKnowledgeSplitter:
    """统一的知识库切块入口。"""

    def __init__(self, chunk_size: int = 600, chunk_overlap: int = 80):
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def split(self, documents: list[Document], strategy: str) -> list[Document]:
        # 这里统一分派切块策略，外部不需要知道具体文件类型的处理细节。
        if strategy == "recursive":
            return self._recursive(documents)
        if strategy == "markdown_title_aware":
            return self._markdown_title_aware(documents)
        if strategy == "csv_row_aware":
            return self._csv_row_aware(documents)
        raise KnowledgeBaseError(f"不支持的chunk策略: {strategy}")

    def _recursive(self, documents: list[Document]) -> list[Document]:
        # 默认用 LangChain 的递归切分器；依赖缺失时退回本文件内的简单切分。
        if RecursiveCharacterTextSplitter is None:
            return self._fallback_recursive(documents)

        splitter = RecursiveCharacterTextSplitter(
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
            separators=["\n\n", "\n", "。", "！", "？", ".", "!", "?", " ", ""],
        )
        return splitter.split_documents(documents)

    def _fallback_recursive(self, documents: list[Document]) -> list[Document]:
        # 简单 fallback 只按字符窗口切分，用于测试或依赖不可用的轻量环境。
        chunks: list[Document] = []
        step = max(1, self.chunk_size - self.chunk_overlap)
        for doc in documents:
            text = doc.page_content or ""
            if len(text) <= self.chunk_size:
                chunks.append(doc)
                continue
            for start in range(0, len(text), step):
                chunk_text = text[start:start + self.chunk_size]
                if chunk_text:
                    chunks.append(Document(page_content=chunk_text, metadata=dict(doc.metadata)))
        return chunks

    def _markdown_title_aware(self, documents: list[Document]) -> list[Document]:
        # Markdown 先按标题拆成 section，再走 recursive，便于检索结果带上主题边界。
        title_docs: list[Document] = []
        for doc in documents:
            title_docs.extend(self._split_markdown_document(doc))
        return self._recursive(title_docs)

    def _split_markdown_document(self, doc: Document) -> list[Document]:
        # 只识别一级文本行中的标题，不尝试解析完整 Markdown AST，保持实现轻量。
        sections: list[Document] = []
        current_title = ""
        current_lines: list[str] = []

        for line in doc.page_content.splitlines():
            if line.lstrip().startswith("#"):
                if current_lines:
                    sections.append(self._make_section(doc, current_title, current_lines))
                    current_lines = []
                current_title = line.strip()
                current_lines.append(line)
            else:
                current_lines.append(line)

        if current_lines:
            sections.append(self._make_section(doc, current_title, current_lines))
        return sections or [doc]

    def _make_section(self, doc: Document, title: str, lines: list[str]) -> Document:
        # 将标题写入 metadata，后续摘要或调试时能知道 chunk 来源段落。
        metadata = dict(doc.metadata)
        if title:
            metadata["markdown_title"] = title.lstrip("#").strip()
        return Document(page_content="\n".join(lines).strip(), metadata=metadata)

    def _csv_row_aware(self, documents: list[Document]) -> list[Document]:
        # CSVLoader 通常一行一个 Document，这里保留行索引用于检索去重和定位。
        chunks: list[Document] = []
        for index, doc in enumerate(documents):
            text = doc.page_content.strip()
            if not text:
                continue
            metadata = dict(doc.metadata)
            metadata.setdefault("csv_row_index", index)
            chunks.append(Document(page_content=text, metadata=metadata))
        return chunks


def split_knowledge_documents(
    documents: list[Document],
    strategy: str,
    chunk_size: int = 600,
    chunk_overlap: int = 80,
) -> list[Document]:
    """切分知识库文档。"""
    return TravelKnowledgeSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    ).split(documents, strategy)
