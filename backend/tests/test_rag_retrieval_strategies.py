from types import SimpleNamespace

from app.rag.retrieval import RetrievalStrategyConfig, retrieve_with_strategy


class FakeRetriever:
    def __init__(self, fail_on=None):
        self.queries = []
        self.fail_on = fail_on or set()

    def invoke(self, query):
        self.queries.append(query)
        if query in self.fail_on:
            raise RuntimeError("boom")
        return [SimpleNamespace(page_content=f"doc:{query}", metadata={"source": query})]


def test_dense_default_retrieves_original_query():
    retriever = FakeRetriever()

    docs = retrieve_with_strategy(retriever, "北京地铁", RetrievalStrategyConfig())

    assert retriever.queries == ["北京地铁"]
    assert docs[0].page_content == "doc:北京地铁"


def test_mqe_generates_expanded_queries_and_retrieves():
    retriever = FakeRetriever()
    config = RetrievalStrategyConfig(
        strategy="mqe",
        mqe_query_count=3,
        query_generator=lambda query: [f"{query} 预算", f"{query} 地铁"],
    )

    docs = retrieve_with_strategy(retriever, "北京旅行", config)

    assert retriever.queries == ["北京旅行", "北京旅行 预算", "北京旅行 地铁"]
    assert len(docs) == 3


def test_mqe_falls_back_to_original_query_when_generation_fails():
    retriever = FakeRetriever()

    def bad_generator(_query):
        raise RuntimeError("bad")

    docs = retrieve_with_strategy(
        retriever,
        "北京旅行",
        RetrievalStrategyConfig(strategy="mqe", query_generator=bad_generator),
    )

    assert retriever.queries == ["北京旅行"]
    assert docs[0].page_content == "doc:北京旅行"


def test_hyde_generates_hypothetical_doc_and_retrieves():
    retriever = FakeRetriever()
    config = RetrievalStrategyConfig(
        strategy="hyde",
        hyde_enabled=True,
        hyde_generator=lambda query: f"假设文档:{query}",
    )

    docs = retrieve_with_strategy(retriever, "杭州自然风光", config)

    assert retriever.queries == ["假设文档:杭州自然风光"]
    assert docs[0].page_content == "doc:假设文档:杭州自然风光"


def test_hyde_falls_back_when_generation_fails():
    retriever = FakeRetriever()

    def bad_generator(_query):
        raise RuntimeError("bad")

    docs = retrieve_with_strategy(
        retriever,
        "杭州自然风光",
        RetrievalStrategyConfig(strategy="hyde", hyde_enabled=True, hyde_generator=bad_generator),
    )

    assert retriever.queries == ["杭州自然风光"]
    assert docs[0].page_content == "doc:杭州自然风光"
