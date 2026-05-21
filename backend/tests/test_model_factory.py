import sys
import types

from app.model import factory


class FakeDashScopeEmbeddings:
    def __init__(self, model, dashscope_api_key):
        self.model = model
        self.dashscope_api_key = dashscope_api_key


def install_fake_dashscope_embeddings(monkeypatch):
    langchain_community = types.ModuleType("langchain_community")
    embeddings_module = types.ModuleType("langchain_community.embeddings")
    embeddings_module.DashScopeEmbeddings = FakeDashScopeEmbeddings
    monkeypatch.setitem(sys.modules, "langchain_community", langchain_community)
    monkeypatch.setitem(sys.modules, "langchain_community.embeddings", embeddings_module)


def clear_embedding_env(monkeypatch):
    for key in ["EMBEDDING_API_KEY", "DASHSCOPE_API_KEY", "LLM_API_KEY", "EMBEDDING_MODEL_ID"]:
        monkeypatch.delenv(key, raising=False)


def test_get_embedding_model_uses_dashscope_embeddings(monkeypatch):
    factory.get_embedding_model.cache_clear()
    install_fake_dashscope_embeddings(monkeypatch)
    clear_embedding_env(monkeypatch)
    monkeypatch.setenv("EMBEDDING_API_KEY", "embedding-key")
    monkeypatch.setenv("EMBEDDING_MODEL_ID", "text-embedding-v4")

    model = factory.get_embedding_model()

    assert isinstance(model, FakeDashScopeEmbeddings)
    assert model.model == "text-embedding-v4"
    assert model.dashscope_api_key == "embedding-key"
    factory.get_embedding_model.cache_clear()


def test_embedding_api_key_priority(monkeypatch):
    factory.get_embedding_model.cache_clear()
    install_fake_dashscope_embeddings(monkeypatch)
    clear_embedding_env(monkeypatch)
    monkeypatch.setenv("LLM_API_KEY", "llm-key")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "dashscope-key")
    monkeypatch.setenv("EMBEDDING_API_KEY", "embedding-key")

    model = factory.get_embedding_model()
    assert model.dashscope_api_key == "embedding-key"

    factory.get_embedding_model.cache_clear()
    monkeypatch.delenv("EMBEDDING_API_KEY", raising=False)
    model = factory.get_embedding_model()
    assert model.dashscope_api_key == "dashscope-key"

    factory.get_embedding_model.cache_clear()
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    model = factory.get_embedding_model()
    assert model.dashscope_api_key == "llm-key"
    factory.get_embedding_model.cache_clear()

