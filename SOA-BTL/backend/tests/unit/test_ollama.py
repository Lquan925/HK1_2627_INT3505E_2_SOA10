import json

import httpx
import pytest

from student_assistant.integrations.llm import LLMClient, LLMError
from student_assistant.integrations.embeddings import EmbeddingClient, EmbeddingError


CONFIG = {"LLM_PROVIDER": "ollama", "LLM_MODEL": "qwen3:4b",
          "EMBEDDING_PROVIDER": "ollama", "EMBEDDING_MODEL": "embeddinggemma",
          "EMBEDDING_DIMENSIONS": 2, "AI_REQUEST_TIMEOUT_SECONDS": 30}


def test_local_llm_disables_thinking_and_validates_sources():
    def handler(request):
        data = json.loads(request.content)
        assert str(request.url) == "http://127.0.0.1:11434/api/chat"
        assert data["think"] is False and data["stream"] is False
        assert data["format"]["type"] == "object"
        return httpx.Response(200, json={"done": True, "done_reason": "stop", "message": {
            "role": "assistant", "content": json.dumps({"content": "Answer", "answer_status": "ANSWERED",
                "has_external_knowledge": False, "external_knowledge_note": None,
                "citations": [{"chunk_id": "source", "quote": "invented"}]})}})
    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = LLMClient(CONFIG, http_client=http)
    with pytest.raises(LLMError) as error:
        client.answer_question("Question", [{"chunk_id": "source", "text": "Actual source"}])
    assert error.value.code == "LLM_RESPONSE_INVALID"
    client.close()
    assert http.is_closed


def test_local_embeddings_no_key_and_no_truncation():
    def handler(request):
        data = json.loads(request.content)
        assert data["truncate"] is False and data["dimensions"] == 2
        return httpx.Response(200, json={"embeddings": [[1, 0]]})
    client = EmbeddingClient(CONFIG, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert client.embedding_profile() == ("embeddinggemma", 2)
    assert client.embed_texts(["Public text"], "embeddinggemma", 2) == [[1, 0]]
    client.close()


@pytest.mark.parametrize("status,code", [(404, "OLLAMA_MODEL_UNAVAILABLE"), (500, "OLLAMA_UNAVAILABLE")])
def test_server_errors_do_not_expose_body(status, code):
    client = LLMClient(CONFIG, http_client=httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(status, json={"error": "private text"}))))
    with pytest.raises(LLMError) as error:
        client.answer_question("Question", [], mode="GENERAL")
    assert error.value.code == code and "private" not in str(error.value)
    client.close()


def test_vector_dimensions_checked():
    client = EmbeddingClient(CONFIG, http_client=httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"embeddings": [[1, 0, 0]]}))))
    with pytest.raises(EmbeddingError):
        client.embed_texts(["text"], "embeddinggemma", 2)
    client.close()


def test_general_schema_forces_external_flag_without_citations():
    def handler(request):
        data = json.loads(request.content)
        prompt = data["messages"][0]["content"]
        payload = json.loads(data["messages"][1]["content"])
        assert "GENERAL" in prompt and "COURSE_CONTEXT" not in prompt
        assert "excerpts" not in payload
        assert payload["mode"] == "GENERAL"
        schema = data["format"]["properties"]
        assert schema["has_external_knowledge"]["enum"] == [True]
        assert schema["citations"]["maxItems"] == 0
        return httpx.Response(200, json={"done": True, "done_reason": "stop", "message": {
            "role": "assistant", "content": json.dumps({"content": "General answer", "answer_status": "ANSWERED",
            "has_external_knowledge": True, "external_knowledge_note": "General knowledge", "citations": []})}})
    client = LLMClient(CONFIG, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert client.answer_question("Question", [], mode="GENERAL")["has_external_knowledge"] is True
    client.close()


def test_large_context_rejected_before_network():
    def handler(request):
        pytest.fail("Oversized context must not reach server")
    client = LLMClient(CONFIG, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(LLMError) as error:
        client.answer_question("Question", [{"chunk_id": "source", "text": "x" * 12000}])
    assert error.value.code == "OLLAMA_CONTEXT_TOO_LARGE"
    client.close()
