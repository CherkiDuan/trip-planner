import sys
import types

from app.rag.loaders.document_loader import Document
from app.rag.loaders import TravelKnowledgeLoader
from app.rag.splitters import TravelKnowledgeSplitter, choose_chunk_strategy
from app.rag.vector_store import KnowledgeBaseError


def test_txt_loader_success():
    docs = TravelKnowledgeLoader().load("tips.txt", "北京地铁出行".encode("utf-8"), {"source_name": "tips.txt"})

    assert docs[0].page_content == "北京地铁出行"
    assert docs[0].metadata["source_name"] == "tips.txt"


def test_md_loader_success():
    docs = TravelKnowledgeLoader().load("tips.md", "# 标题\n内容".encode("utf-8"), {"source_name": "tips.md"})

    assert "# 标题" in docs[0].page_content


def test_pdf_loader_success(monkeypatch):
    class FakePyPDFLoader:
        def __init__(self, path):
            self.path = path

        def load(self):
            return [Document(page_content="PDF旅行建议", metadata={"page": 0})]

    monkeypatch.setitem(
        sys.modules,
        "langchain_community.document_loaders",
        types.SimpleNamespace(PyPDFLoader=FakePyPDFLoader),
    )

    docs = TravelKnowledgeLoader().load("tips.pdf", b"%PDF fake", {"source_name": "tips.pdf"})

    assert docs[0].page_content == "PDF旅行建议"
    assert docs[0].metadata["source_name"] == "tips.pdf"


def test_csv_loader_success(monkeypatch):
    class FakeCSVLoader:
        def __init__(self, file_path, encoding):
            self.file_path = file_path
            self.encoding = encoding

        def load(self):
            return [Document(page_content="city: 北京\nadvice: 坐地铁", metadata={"row": 0})]

    monkeypatch.setitem(
        sys.modules,
        "langchain_community.document_loaders",
        types.SimpleNamespace(CSVLoader=FakeCSVLoader),
    )

    docs = TravelKnowledgeLoader().load("tips.csv", "city,advice\n北京,坐地铁".encode("utf-8"), {"source_name": "tips.csv"})

    assert "北京" in docs[0].page_content
    assert docs[0].metadata["source_name"] == "tips.csv"


def test_unsupported_loader_type_raises_clear_error():
    try:
        TravelKnowledgeLoader().load("tips.docx", b"bad", {})
    except KnowledgeBaseError as exc:
        assert ".txt" in str(exc)
        assert ".csv" in str(exc)
    else:
        raise AssertionError("unsupported file type should raise")


def test_recursive_splitter_splits_documents():
    splitter = TravelKnowledgeSplitter(chunk_size=20, chunk_overlap=0)
    docs = splitter.split([Document(page_content="北京地铁出行建议。" * 5, metadata={})], "recursive")

    assert len(docs) > 1


def test_markdown_title_aware_splitter_keeps_titles():
    splitter = TravelKnowledgeSplitter(chunk_size=80, chunk_overlap=0)
    docs = splitter.split(
        [Document(page_content="# 交通\n坐地铁\n# 美食\n吃小吃", metadata={})],
        "markdown_title_aware",
    )

    titles = {doc.metadata.get("markdown_title") for doc in docs}
    assert "交通" in titles
    assert "美食" in titles


def test_csv_row_aware_splitter_keeps_rows():
    splitter = TravelKnowledgeSplitter()
    docs = splitter.split(
        [
            Document(page_content="city: 北京\nadvice: 坐地铁", metadata={}),
            Document(page_content="city: 上海\nadvice: 坐地铁", metadata={}),
        ],
        "csv_row_aware",
    )

    assert len(docs) == 2
    assert docs[0].metadata["csv_row_index"] == 0


def test_choose_chunk_strategy_defaults_by_extension():
    assert choose_chunk_strategy("a.txt") == "recursive"
    assert choose_chunk_strategy("a.md") == "markdown_title_aware"
    assert choose_chunk_strategy("a.pdf") == "recursive"
    assert choose_chunk_strategy("a.csv") == "csv_row_aware"
