"""DocumentAI glue preserves shared configuration, errors and client ownership."""

import json

from flask import Flask
import httpx
import pytest

from student_assistant.integrations.embeddings import EmbeddingClient, EmbeddingError
from student_assistant.integrations.llm import LLMClient, LLMError
from student_assistant.modules.documents import ai
from student_assistant.modules.documents.errors import DocumentError


@pytest.fixture
def app():
    app = Flask(__name__)
    app.config.update(
        EMBEDDING_PROVIDER="openai", EMBEDDING_API_KEY="test-key",
        EMBEDDING_MODEL="text-embedding-3-small", EMBEDDING_DIMENSIONS=2,
        LLM_PROVIDER="openai", LLM_API_KEY="test-key", LLM_MODEL="test-model",
        AI_MAX_RETRIES=0,
    )
    return app


def test_adapter_is_lazy_and_can_be_created_without_app_or_credentials(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Adapter construction must not create clients")

    monkeypatch.setattr(ai, "EmbeddingClient", unexpected)
    monkeypatch.setattr(ai, "LLMClient", unexpected)
    assert isinstance(ai.DocumentAIAdapter(), ai.DocumentAIAdapter)


def test_embedding_profile_and_vectors_use_real_client_and_same_config(app, monkeypatch):
    received = []
    clients = []

    def handle(request):
        payload = json.loads(request.content)
        assert payload["input"] == ["Đoạn nguồn A", "Đoạn nguồn B"]
        assert payload["model"] == app.config["EMBEDDING_MODEL"]
        assert payload["dimensions"] == app.config["EMBEDDING_DIMENSIONS"]
        return httpx.Response(200, json={
            "model": "text-embedding-3-small", "object": "list",
            "data": [{"index": 1, "embedding": [0.0, 1.0], "object": "embedding"},
                     {"index": 0, "embedding": [1.0, 0.0], "object": "embedding"}],
        })

    def build(config):
        received.append(config)
        http = httpx.Client(transport=httpx.MockTransport(handle))
        clients.append(http)
        return EmbeddingClient(config, http_client=http)

    monkeypatch.setattr(ai, "EmbeddingClient", build)
    adapter = ai.DocumentAIAdapter()
    with app.app_context():
        profile = adapter.embedding_profile()
        assert profile == ("text-embedding-3-small", 2)
        assert adapter.embed_texts(["Đoạn nguồn A", "Đoạn nguồn B"], *profile) == [[1.0, 0.0], [0.0, 1.0]]
    assert received == [app.config, app.config]
    assert len(clients) == 2 and all(client.is_closed for client in clients)


def test_summary_uses_real_llm_and_citations_and_closes_client(app, monkeypatch):
    excerpt = {"chunk_id": "chunk-1", "text": "SOA gồm các dịch vụ.", "location_label": "Slide 1"}
    answer = {"summary": "Tóm tắt SOA", "citations": [{"chunk_id": "chunk-1", "quote": "các dịch vụ"}]}

    def handle(request):
        payload = json.loads(request.content)
        assert payload["model"] == "test-model"
        inputs = json.loads(payload["input"])
        assert inputs == {"excerpts": [excerpt], "detail_level": "SHORT", "topic": "SOA"}
        return httpx.Response(200, json={
            "id": "response-test", "object": "response", "created_at": 0,
            "status": "completed", "model": "test-model",
            "output": [{"id": "message-test", "type": "message", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": json.dumps(answer), "annotations": []}]}],
        })

    http = httpx.Client(transport=httpx.MockTransport(handle))

    def build(config):
        assert config is app.config
        return LLMClient(config, http_client=http)

    monkeypatch.setattr(ai, "LLMClient", build)
    with app.app_context():
        assert ai.DocumentAIAdapter().summarize_excerpts([excerpt], "SHORT", "SOA") == answer
    assert http.is_closed


@pytest.mark.parametrize("method,args,client_name,error", [
    ("embedding_profile", (), "EmbeddingClient", EmbeddingError(503, "EMBEDDING_CONFIG_INVALID", "Cấu hình chưa hợp lệ.")),
    ("embed_texts", (["text"], "model", 2), "EmbeddingClient", EmbeddingError(504, "EMBEDDING_TIMEOUT", "Quá thời gian.")),
    ("summarize_excerpts", ([], "SHORT", None), "LLMClient", LLMError(422, "LLM_REFUSED", "Không thể xử lý yêu cầu.")),
])
@pytest.mark.parametrize("during_construction", [False, True])
def test_safe_errors_are_translated_and_existing_clients_closed(app, monkeypatch, method, args, client_name, error,
                                                               during_construction):
    closed = []

    class FailingClient:
        def __init__(self, config):
            assert config is app.config
            if during_construction:
                raise error

        def close(self):
            closed.append(True)

        def __getattr__(self, name):
            def fail(*args):
                raise error
            return fail

    monkeypatch.setattr(ai, client_name, FailingClient)
    with app.app_context(), pytest.raises(DocumentError) as caught:
        getattr(ai.DocumentAIAdapter(), method)(*args)
    assert (caught.value.status, caught.value.code, str(caught.value)) == (error.status, error.code, str(error))
    assert closed == ([] if during_construction else [True])


@pytest.mark.parametrize("method,args,expected", [
    ("embedding_profile", (), "EMBEDDING_CONFIG_INVALID"),
    ("embed_texts", (["source"], "model", 2), "EMBEDDING_CONFIG_INVALID"),
    ("summarize_excerpts", ([], "SHORT"), "LLM_CONFIG_INVALID"),
])
def test_missing_real_configuration_fails_without_network(app, method, args, expected):
    app.config.update(EMBEDDING_API_KEY="", LLM_API_KEY="")
    with app.app_context(), pytest.raises(DocumentError) as caught:
        getattr(ai.DocumentAIAdapter(), method)(*args)
    assert (caught.value.status, caught.value.code) == (503, expected)


def test_unexpected_failure_still_closes_client(app, monkeypatch):
    closed = []

    class BrokenClient:
        def __init__(self, config):
            pass

        def embedding_profile(self):
            raise RuntimeError("unexpected error")

        def close(self):
            closed.append(True)

    monkeypatch.setattr(ai, "EmbeddingClient", BrokenClient)
    with app.app_context(), pytest.raises(RuntimeError):
        ai.DocumentAIAdapter().embedding_profile()
    assert closed == [True]
