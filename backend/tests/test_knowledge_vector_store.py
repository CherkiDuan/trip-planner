import threading
import sys
import types

from app.rag.vector_store import KnowledgeBaseError, TravelVectorStoreService


class FakeVectorStore:
    def __init__(self):
        self.added = []
        self.deleted = []
        self.persisted = 0

    def add_documents(self, docs, ids):
        self.added.append((docs, ids))

    def delete(self, ids):
        self.deleted.append(ids)

    def persist(self):
        self.persisted += 1

    def as_retriever(self, search_kwargs=None):
        return types.SimpleNamespace(search_kwargs=search_kwargs or {})


def make_service(tmp_path, provider="chroma"):
    service = TravelVectorStoreService.__new__(TravelVectorStoreService)
    service.settings = types.SimpleNamespace(
        travel_knowledge_collection="travel_knowledge",
        travel_knowledge_top_k=3,
        travel_knowledge_chunk_size=600,
        travel_knowledge_chunk_overlap=80,
        travel_knowledge_chunk_strategy="",
        travel_knowledge_retrieval_strategy="dense_default",
        travel_knowledge_mqe_query_count=3,
        travel_knowledge_hyde_enabled=False,
        travel_knowledge_use_chroma=True,
        travel_knowledge_vector_store=provider,
        milvus_uri="http://localhost:19530",
        milvus_token="",
        milvus_collection="travel_knowledge",
        milvus_db_name="",
        milvus_consistency_level="Session",
        milvus_manifest_directory=str(tmp_path / "milvus"),
    )
    service.provider = provider
    service.provider_label = service._provider_label(provider)
    service.base_data_path = tmp_path / "data"
    service.data_path = service.base_data_path / provider
    service.persist_path = tmp_path / provider
    service.manifest_path = service.persist_path / "manifest.json"
    service.allowed_types = ["txt", "md", "pdf", "csv"]
    service.max_file_size = 5 * 1024 * 1024
    service._lock = threading.Lock()
    service._vector_store = FakeVectorStore()
    service._retriever = None
    service._vector_store_error = ""
    service._vector_store_initialized = True
    service.data_path.mkdir(parents=True, exist_ok=True)
    service.persist_path.mkdir(parents=True, exist_ok=True)

    def split_documents(documents, _filename):
        text = "\n".join(doc.page_content for doc in documents)
        metadata = dict(documents[0].metadata)
        return [
            types.SimpleNamespace(page_content=text[:10], metadata=dict(metadata)),
            types.SimpleNamespace(page_content=text[10:], metadata=dict(metadata)),
        ]

    service._split_documents = split_documents
    return service


def test_upload_file_writes_manifest_and_chroma_chunks(tmp_path):
    service = make_service(tmp_path)

    result = service.upload_file("travel.md", "北京地铁出行建议\n预算控制".encode("utf-8"))

    assert result["success"] is True
    assert result["duplicated"] is False
    assert result["file"]["chunk_count"] == 2
    assert len(service._vector_store.added) == 1
    assert result["file"]["file_md5"] in service._load_manifest()["files"]
    assert result["file"]["vector_store_provider"] == "chroma"
    assert (service.data_path / result["file"]["stored_filename"]).exists()


def test_upload_duplicate_md5_skips_chroma_write(tmp_path):
    service = make_service(tmp_path)
    content = "同一份旅行知识".encode("utf-8")

    first = service.upload_file("a.txt", content)
    second = service.upload_file("b.txt", content)

    assert first["duplicated"] is False
    assert second["duplicated"] is True
    assert len(service._vector_store.added) == 1


def test_delete_file_removes_source_manifest_and_chunks(tmp_path):
    service = make_service(tmp_path)
    uploaded = service.upload_file("travel.txt", "亲子旅行建议".encode("utf-8"))
    file_id = uploaded["file"]["file_id"]
    source_path = service.data_path / uploaded["file"]["stored_filename"]

    result = service.delete_file(file_id)

    assert result["success"] is True
    assert not source_path.exists()
    assert file_id not in service._load_manifest()["files"]
    assert service._vector_store.deleted == [uploaded["file"]["chunk_ids"]]


def test_upload_requires_chroma_for_vector_write(tmp_path):
    service = make_service(tmp_path)
    service._vector_store = None
    service._vector_store_error = "missing embedding"
    service._init_vector_store = lambda: None

    try:
        service.upload_file("travel.txt", "内容".encode("utf-8"))
    except KnowledgeBaseError as exc:
        assert "Chroma不可用" in str(exc)
    else:
        raise AssertionError("upload should require Chroma")


def test_list_files_does_not_initialize_vector_store(tmp_path):
    service = make_service(tmp_path)
    service._vector_store = None
    service._retriever = None
    service._vector_store_initialized = False
    called = {"init": 0}

    def init_vector_store():
        called["init"] += 1

    service._init_vector_store = init_vector_store

    assert service.list_files() == []
    assert called["init"] == 0


def test_search_falls_back_to_simple_search_when_chroma_unavailable(tmp_path):
    service = make_service(tmp_path)
    service._vector_store = None
    service._retriever = None
    (service.data_path / "tips.txt").write_text("北京地铁出行适合预算有限的旅行者", encoding="utf-8")

    results = service.search("北京 地铁")

    assert results
    assert results[0]["metadata"]["retriever"] == "simple"


def test_chroma_and_milvus_manifests_are_separate(tmp_path):
    content = "同一份旅行知识".encode("utf-8")
    chroma_service = make_service(tmp_path, "chroma")
    milvus_service = make_service(tmp_path, "milvus")

    chroma = chroma_service.upload_file("travel.txt", content)
    milvus = milvus_service.upload_file("travel.txt", content)

    assert chroma["duplicated"] is False
    assert milvus["duplicated"] is False
    assert chroma_service.manifest_path != milvus_service.manifest_path
    assert chroma_service.data_path != milvus_service.data_path
    assert chroma["file"]["file_md5"] in chroma_service._load_manifest()["files"]
    assert milvus["file"]["file_md5"] in milvus_service._load_manifest()["files"]
    assert chroma["file"]["source_path"] != milvus["file"]["source_path"]


def test_create_milvus_store_uses_configured_connection(monkeypatch, tmp_path):
    class FakeMilvus:
        last_kwargs = None

        def __init__(self, **kwargs):
            FakeMilvus.last_kwargs = kwargs
            self.alias = "fake_alias"

    class FakeMilvusClient:
        last_kwargs = None

        def __init__(self, **kwargs):
            FakeMilvusClient.last_kwargs = kwargs
            self._using = "fake_alias"

    class FakeConnections:
        calls = []

        @classmethod
        def connect(cls, **kwargs):
            cls.calls.append(kwargs)

    monkeypatch.setitem(sys.modules, "langchain_milvus", types.SimpleNamespace(Milvus=FakeMilvus))
    monkeypatch.setitem(
        sys.modules,
        "pymilvus",
        types.SimpleNamespace(MilvusClient=FakeMilvusClient, connections=FakeConnections),
    )

    import app.model.factory as factory

    monkeypatch.setattr(factory, "get_embedding_model", lambda: "embedding")

    service = make_service(tmp_path, "milvus")
    service.settings.milvus_uri = "http://milvus:19530"
    service.settings.milvus_token = "token"
    service.settings.milvus_collection = "travel_docs"
    service.settings.milvus_db_name = "travel_db"
    service.settings.milvus_consistency_level = "Strong"

    store = service._create_milvus_store()

    assert isinstance(store, FakeMilvus)
    assert FakeMilvus.last_kwargs["collection_name"] == "travel_docs"
    assert FakeMilvus.last_kwargs["connection_args"] == {
        "uri": "http://milvus:19530",
        "token": "token",
        "db_name": "travel_db",
    }
    assert FakeMilvus.last_kwargs["consistency_level"] == "Strong"
    assert FakeMilvus.last_kwargs["embedding_function"] == "embedding"
    assert FakeMilvusClient.last_kwargs == {
        "uri": "http://milvus:19530",
        "token": "token",
        "db_name": "travel_db",
    }
    assert FakeConnections.calls == [{
        "alias": "fake_alias",
        "uri": "http://milvus:19530",
        "token": "token",
        "db_name": "travel_db",
    }]


def test_invalid_provider_raises_clear_error():
    try:
        TravelVectorStoreService.normalize_provider("unknown")
    except KnowledgeBaseError as exc:
        assert "不支持的向量库" in str(exc)
    else:
        raise AssertionError("invalid provider should raise")
