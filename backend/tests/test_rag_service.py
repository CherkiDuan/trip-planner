import app.rag.rag_service as rag_service
from types import SimpleNamespace


class FakeVectorStore:
    def __init__(self, provider=None):
        self.vector_store_provider = provider or "chroma"

    @classmethod
    def normalize_provider(cls, provider):
        if provider in (None, "", "chroma", "milvus", "simple"):
            return provider or None
        raise RuntimeError("invalid provider")

    def search(self, _query):
        return []


def test_get_travel_rag_service_caches_by_provider(monkeypatch):
    monkeypatch.setattr(rag_service, "TravelVectorStoreService", FakeVectorStore)
    rag_service._rag_services.clear()

    chroma = rag_service.get_travel_rag_service("chroma")
    milvus = rag_service.get_travel_rag_service("milvus")

    assert chroma is rag_service.get_travel_rag_service("chroma")
    assert milvus is rag_service.get_travel_rag_service("milvus")
    assert chroma is not milvus
    assert chroma.vector_store.vector_store_provider == "chroma"
    assert milvus.vector_store.vector_store_provider == "milvus"


def test_current_rag_provider_context():
    token = rag_service.set_current_rag_provider("milvus")
    try:
        assert rag_service.get_current_rag_provider() == "milvus"
    finally:
        rag_service.reset_current_rag_provider(token)

    assert rag_service.get_current_rag_provider() is None


def test_rag_search_logs_strategy_and_keeps_empty_result_behavior(monkeypatch):
    messages = []
    seen = {}

    class FakeLogger:
        def info(self, message, *args):
            messages.append(message.format(*args))

        def warning(self, message, *args):
            messages.append(message.format(*args))

    class SearchVectorStore:
        vector_store_provider = "milvus"
        settings = SimpleNamespace(
            travel_knowledge_enabled=True,
            travel_knowledge_retrieval_strategy="dense_default",
            travel_knowledge_mqe_query_count=3,
            travel_knowledge_hyde_enabled=False,
        )

        @classmethod
        def normalize_provider(cls, provider):
            return provider

        def __init__(self, provider=None):
            self.vector_store_provider = provider or "milvus"

        def search(self, query, retrieval_config=None):
            seen["query"] = query
            seen["strategy"] = retrieval_config.strategy
            return []

    monkeypatch.setattr(rag_service, "TravelVectorStoreService", SearchVectorStore)
    monkeypatch.setattr(rag_service, "logger", FakeLogger())

    service = rag_service.TravelRagService(provider="milvus")
    result = service.search("北京 地铁")

    assert result == "暂无可用旅行知识参考"
    assert seen == {"query": "北京 地铁", "strategy": "dense_default"}
    assert any("[rag] event=search_start" in message for message in messages)
    assert any("[rag] event=search_docs" in message and "docs=0" in message for message in messages)
