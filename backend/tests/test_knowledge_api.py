from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

pytest.importorskip("multipart")

from app.api.routes import knowledge


def test_upload_embedding_error_returns_503_without_loguru_keyerror(monkeypatch):
    class FakeVectorStore:
        def upload_file(self, _filename, _content):
            raise RuntimeError("DashScope error: {'error': {'message': 'bad embedding'}}")

    monkeypatch.setattr(knowledge, "_vector_store", lambda _provider=None: FakeVectorStore())

    app = FastAPI()
    app.include_router(knowledge.router, prefix="/api")
    client = TestClient(app)

    response = client.post(
        "/api/knowledge/upload",
        files={"file": ("travel.txt", "旅行知识", "text/plain")},
    )

    assert response.status_code == 503
    assert "知识库暂不可用" in response.json()["detail"]
    assert "bad embedding" in response.json()["detail"]


def test_list_knowledge_files_passes_provider(monkeypatch):
    seen = {}

    class FakeVectorStore:
        vector_store_provider = "milvus"
        vector_store_available = True
        vector_store_error = ""
        chroma_available = False
        chroma_error = ""

        def list_files(self):
            return []

    def fake_vector_store(provider=None):
        seen["provider"] = provider
        return FakeVectorStore()

    monkeypatch.setattr(knowledge, "_vector_store", fake_vector_store)

    app = FastAPI()
    app.include_router(knowledge.router, prefix="/api")
    client = TestClient(app)

    response = client.get("/api/knowledge/list", params={"provider": "milvus"})

    assert response.status_code == 200
    assert seen["provider"] == "milvus"
    assert response.json()["vector_store_provider"] == "milvus"
