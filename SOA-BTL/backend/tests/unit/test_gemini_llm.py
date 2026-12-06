"""Gemini REST behavior without real credentials or network requests."""

from copy import deepcopy
import json
from uuid import uuid4

import httpx
import pytest

from student_assistant.integrations.llm import ANSWER_SCHEMA, SUMMARY_SCHEMA, LLMClient, LLMError


KEY = "test-gemini-private-key"
SOURCE = "SOA tổ chức hệ thống thành các dịch vụ."
EXCERPTS = [{"chunk_id": "chunk-1", "text": SOURCE}]
CONFIG = {
    "LLM_PROVIDER": "gemini", "LLM_API_KEY": KEY, "LLM_MODEL": "gemini-3.8-flash",
    "AI_REQUEST_TIMEOUT_SECONDS": 3, "AI_MAX_RETRIES": 0,
}
ANSWER = {
    "content": "SOA gồm các dịch vụ.", "answer_status": "ANSWERED",
    "has_external_knowledge": False, "external_knowledge_note": None,
    "citations": [{"chunk_id": "chunk-1", "quote": "các dịch vụ"}],
}


def envelope(answer):
    return {"candidates": [{
        "finishReason": "STOP",
        "content": {"role": "model", "parts": [{"text": json.dumps(answer)}]},
    }]}


@pytest.fixture
def make_client():
    clients = []

    def create(handler, **settings):
        http = httpx.Client(transport=httpx.MockTransport(handler))
        client = LLMClient({**CONFIG, **settings}, http_client=http)
        clients.append(client)
        return client

    yield create
    for client in clients:
        client.close()


def test_grounded_answer_uses_native_structured_output_and_shared_validation(make_client):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=envelope(ANSWER))

    client = make_client(handler)
    assert client.answer_question("SOA là gì?", EXCERPTS) == ANSWER
    request, = requests
    assert request.method == "POST"
    assert str(request.url) == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent"
    assert request.headers["x-goog-api-key"] == KEY
    assert KEY not in str(request.url) and KEY not in request.content.decode()
    payload = json.loads(request.content)
    assert json.loads(payload["contents"][0]["parts"][0]["text"])["excerpts"][0]["text"] == SOURCE
    assert SOURCE not in payload["systemInstruction"]["parts"][0]["text"]
    assert payload["generationConfig"]["responseMimeType"] == "application/json"
    assert payload["generationConfig"]["responseJsonSchema"] == ANSWER_SCHEMA


def test_general_mode_has_general_instructions_and_no_document_payload(make_client):
    answer = {**ANSWER, "has_external_knowledge": True, "external_knowledge_note": "Kiến thức chung.", "citations": []}

    def handler(request):
        payload = json.loads(request.content)
        assert "GENERAL" in payload["systemInstruction"]["parts"][0]["text"]
        assert "excerpts" not in json.loads(payload["contents"][0]["parts"][0]["text"])
        return httpx.Response(200, json=envelope(answer))

    assert make_client(handler).answer_question("SOA?", [], mode="GENERAL") == answer


def test_summary_and_custom_structured_tasks(make_client):
    calls = []
    summary = {"summary": "SOA gồm các dịch vụ.", "citations": ANSWER["citations"]}

    def handler(request):
        payload = json.loads(request.content)
        calls.append(payload)
        return httpx.Response(200, json=envelope(summary if len(calls) == 1 else {"score": 3}))

    client = make_client(handler)
    assert client.summarize_excerpts(EXCERPTS, "SHORT") == summary
    schema = {"type": "object", "properties": {"score": {"type": "integer"}}, "required": ["score"]}
    assert client.complete_structured("quiz", schema, "Đánh giá quiz.", {"question": "SOA?"}) == {"score": 3}
    assert calls[1]["generationConfig"]["responseJsonSchema"] == schema
    assert calls[1]["systemInstruction"]["parts"][0]["text"] == "Đánh giá quiz."


def test_gemini_cannot_invent_citations(make_client):
    answer = {**ANSWER, "citations": [{"chunk_id": "made-up", "quote": SOURCE}]}
    client = make_client(lambda _: httpx.Response(200, json=envelope(answer)))
    with pytest.raises(LLMError, match="trích dẫn") as caught:
        client.answer_question("SOA?", EXCERPTS)
    assert caught.value.code == "LLM_RESPONSE_INVALID"


def test_summary_regenerates_invalid_citation_once_and_constrains_sources(make_client):
    calls = []
    valid = {"summary": "SOA gồm các dịch vụ.", "citations": ANSWER["citations"]}

    def handler(request):
        payload = json.loads(request.content)
        calls.append(payload)
        schema = payload["generationConfig"]["responseJsonSchema"]
        assert schema["properties"]["citations"]["minItems"] == 1
        properties = schema["properties"]["citations"]["items"]["properties"]
        assert properties["chunk_id"]["enum"] == ["chunk-1"]
        assert "maxLength" not in properties["quote"]
        assert "TÓM TẮT TÀI LIỆU" in payload["systemInstruction"]["parts"][0]["text"]
        if len(calls) == 1:
            return httpx.Response(200, json=envelope({**valid, "citations": [{"chunk_id": "chunk-1", "quote": "made up"}]}))
        inputs = json.loads(payload["contents"][0]["parts"][0]["text"])
        assert inputs["excerpts"][0]["text"] == SOURCE
        assert "validation_feedback" in inputs
        assert "made up" not in inputs["validation_feedback"]
        return httpx.Response(200, json=envelope(valid))

    original_schema = deepcopy(SUMMARY_SCHEMA)
    assert make_client(handler).summarize_excerpts(EXCERPTS, "SHORT") == valid
    assert len(calls) == 2
    assert SUMMARY_SCHEMA == original_schema


def test_summary_rejects_repeated_invalid_quotes_without_unbounded_retry(make_client):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=envelope({"summary": "Summary", "citations": [
            {"chunk_id": "chunk-1", "quote": "invented quote"},
        ]}))

    with pytest.raises(LLMError) as caught:
        make_client(handler).summarize_excerpts(EXCERPTS, "SHORT")
    assert caught.value.code == "LLM_RESPONSE_INVALID"
    assert len(calls) == 2


def test_summary_does_not_regenerate_http_failure(make_client):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(503, json={})

    with pytest.raises(LLMError) as caught:
        make_client(handler).summarize_excerpts(EXCERPTS, "SHORT")
    assert caught.value.code == "LLM_UNAVAILABLE"
    assert len(calls) == 1


@pytest.mark.parametrize("valid_quote", [True, False])
def test_long_pdf_uses_compact_source_ids_but_validates_original_chunks(make_client, valid_quote):
    excerpts = [{"chunk_id": str(uuid4()), "text": f"Original text of source number {i}."} for i in range(36)]
    original = deepcopy(excerpts)
    calls = []

    def handler(request):
        calls.append(request)
        payload = json.loads(request.content)
        inputs = json.loads(payload["contents"][0]["parts"][0]["text"])
        assert inputs["excerpts"][0]["chunk_id"] == "s1"
        assert inputs["excerpts"][0]["text"] == excerpts[0]["text"]
        schema = payload["generationConfig"]["responseJsonSchema"]
        ids = schema["properties"]["citations"]["items"]["properties"]["chunk_id"]["enum"]
        assert ids == [f"s{i}" for i in range(1, 37)]
        # A quote from a different known chunk must still fail validation.
        quote = excerpts[0 if valid_quote else 1]["text"]
        return httpx.Response(200, json=envelope({"summary": "Summary", "citations": [
            {"chunk_id": "s1", "quote": quote},
        ]}))

    client = make_client(handler)
    if valid_quote:
        result = client.summarize_excerpts(excerpts, "DETAILED")
        assert result["citations"] == [{"chunk_id": excerpts[0]["chunk_id"], "quote": excerpts[0]["text"]}]
        assert len(calls) == 1
    else:
        with pytest.raises(LLMError) as caught:
            client.summarize_excerpts(excerpts, "DETAILED")
        assert caught.value.code == "LLM_RESPONSE_INVALID"
        assert len(calls) == 2
    assert excerpts == original


@pytest.mark.parametrize("field,value", [
    ("LLM_API_KEY", ""), ("LLM_API_KEY", "private\nkey"), ("LLM_API_KEY", "khóa"),
    ("LLM_MODEL", "models/gemini-flash"), ("LLM_MODEL", "../other?key=secret"),
    ("AI_REQUEST_TIMEOUT_SECONDS", float("nan")), ("AI_MAX_RETRIES", True),
])
def test_invalid_config_fails_before_network(field, value):
    with pytest.raises(LLMError) as caught:
        LLMClient({**CONFIG, field: value})
    assert caught.value.code == "LLM_CONFIG_INVALID"


@pytest.mark.parametrize("body,code,status", [
    ({"promptFeedback": {"blockReason": "SAFETY"}}, "LLM_REFUSED", 422),
    ({"candidates": [{"finishReason": "SAFETY"}]}, "LLM_REFUSED", 422),
    ({"candidates": [{"finishReason": "MAX_TOKENS"}]}, "LLM_RESPONSE_INCOMPLETE", 503),
    ({}, "LLM_RESPONSE_INVALID", 503),
    ({"promptFeedback": []}, "LLM_RESPONSE_INVALID", 503),
    ({"candidates": [None]}, "LLM_RESPONSE_INVALID", 503),
    ({"candidates": [{"finishReason": "STOP", "content": {"role": "user", "parts": []}}]}, "LLM_RESPONSE_INVALID", 503),
])
def test_blocked_incomplete_and_malformed_responses_are_controlled(make_client, body, code, status):
    client = make_client(lambda _: httpx.Response(200, json=body))
    with pytest.raises(LLMError) as caught:
        client.answer_question("SOA?", EXCERPTS)
    assert (caught.value.code, caught.value.status) == (code, status)


@pytest.mark.parametrize("parts", [
    [{"text": "{broken"}], [{"text": "[]"}], [{"functionCall": {"name": "unexpected"}}],
    [{"text": "{}", "thought": "false"}], [{"text": "{}"}, {"text": "{}"}],
])
def test_invalid_json_and_unexpected_parts_are_rejected(make_client, parts):
    body = envelope(ANSWER)
    body["candidates"][0]["content"]["parts"] = parts
    client = make_client(lambda _: httpx.Response(200, json=body))
    with pytest.raises(LLMError) as caught:
        client.answer_question("SOA?", EXCERPTS)
    assert caught.value.code == "LLM_RESPONSE_INVALID"


def test_thought_parts_are_not_mixed_with_json(make_client):
    body = envelope(ANSWER)
    body["candidates"][0]["content"]["parts"].insert(0, {"thought": True, "text": "private reasoning"})
    client = make_client(lambda _: httpx.Response(200, json=body))
    assert client.answer_question("SOA?", EXCERPTS) == ANSWER


@pytest.mark.parametrize("http_status,code,status", [
    (400, "LLM_INPUT_INVALID", 422), (401, "LLM_UNAVAILABLE", 503),
    (403, "LLM_UNAVAILABLE", 503), (404, "LLM_UNAVAILABLE", 503),
    (429, "LLM_UNAVAILABLE", 503), (503, "LLM_UNAVAILABLE", 503),
    (302, "LLM_UNAVAILABLE", 503),
])
def test_http_failures_do_not_expose_keys_or_provider_body(make_client, http_status, code, status):
    client = make_client(lambda _: httpx.Response(http_status, json={"error": {"message": f"{KEY} {SOURCE}"}},
                                                 headers={"location": "https://example.com"}))
    with pytest.raises(LLMError) as caught:
        client.answer_question("SOA?", EXCERPTS)
    assert (caught.value.code, caught.value.status) == (code, status)
    assert caught.value.provider_status == http_status
    assert KEY not in str(caught.value) and SOURCE not in str(caught.value)


@pytest.mark.parametrize("exception,status,code", [
    (httpx.ReadTimeout, 504, "LLM_TIMEOUT"), (httpx.ConnectError, 503, "LLM_UNAVAILABLE"),
])
def test_network_failures_are_controlled(make_client, exception, status, code):
    def handler(request):
        raise exception(KEY, request=request)

    with pytest.raises(LLMError) as caught:
        make_client(handler).answer_question("SOA?", EXCERPTS)
    assert (caught.value.status, caught.value.code) == (status, code)
    assert KEY not in str(caught.value)


def test_retries_are_bounded_and_client_closes(make_client, monkeypatch):
    monkeypatch.setattr("student_assistant.integrations.gemini.time.sleep", lambda _: None)
    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(429, json={})
        return httpx.Response(200, json=envelope(deepcopy(ANSWER)))

    client = make_client(handler, AI_MAX_RETRIES=1)
    assert client.answer_question("SOA?", EXCERPTS) == ANSWER
    assert len(requests) == 2
    client.close()
    assert client._client.is_closed


def test_bad_request_is_not_retried(make_client, monkeypatch):
    def unexpected_sleep(_):
        pytest.fail("Bad requests must not be retried")

    monkeypatch.setattr("student_assistant.integrations.gemini.time.sleep", unexpected_sleep)
    client = make_client(lambda _: httpx.Response(400, json={}), AI_MAX_RETRIES=2)
    with pytest.raises(LLMError) as caught:
        client.answer_question("SOA?", EXCERPTS)
    assert caught.value.code == "LLM_INPUT_INVALID"


def test_grounded_answer_maps_pdf_newline_quote_to_exact_source_slice(make_client):
    slide_text = "6 Architectural Constraints:\n1. Client-Server\n2. Stateless\n3. Cacheable"
    excerpts = [{"chunk_id": "chunk-slide", "text": slide_text}]
    answer = {
        "content": "REST có 6 ràng buộc kiến trúc.",
        "answer_status": "ANSWERED",
        "has_external_knowledge": False,
        "external_knowledge_note": None,
        "citations": [{"chunk_id": "chunk-slide", "quote": "6 Architectural Constraints: 1. Client-Server 2. Stateless"}],
    }
    result = make_client(lambda _: httpx.Response(200, json=envelope(answer))).answer_question("6 ràng buộc REST?", excerpts)
    quote = result["citations"][0]["quote"]
    assert quote == "6 Architectural Constraints:\n1. Client-Server\n2. Stateless"
    assert quote in slide_text


def test_grounded_answer_regenerates_once_and_uses_compact_aliases_for_many_chunks(make_client):
    excerpts = [{"chunk_id": str(uuid4()), "text": f"REST constraint {i}: Stateless communication."} for i in range(12)]
    calls = []

    def handler(request):
        payload = json.loads(request.content)
        calls.append(payload)
        inputs = json.loads(payload["contents"][0]["parts"][0]["text"])
        assert inputs["excerpts"][0]["chunk_id"] == "s1"
        schema = payload["generationConfig"]["responseJsonSchema"]
        assert schema["properties"]["external_knowledge_note"] == {"type": "null"}
        assert schema["properties"]["citations"]["items"]["properties"]["chunk_id"]["enum"] == [f"s{i}" for i in range(1, 13)]
        if len(calls) == 1:
            return httpx.Response(200, json=envelope({
                "content": "REST là stateless.", "answer_status": "ANSWERED",
                "has_external_knowledge": False, "external_knowledge_note": "",
                "citations": [{"chunk_id": "s1", "quote": "Stateless communication."}],
            }))
        assert "validation_feedback" in inputs
        return httpx.Response(200, json=envelope({
            "content": "REST là stateless.", "answer_status": "ANSWERED",
            "has_external_knowledge": False, "external_knowledge_note": None,
            "citations": [{"chunk_id": "s1", "quote": "Stateless communication."}],
        }))

    result = make_client(handler).answer_question("REST?", excerpts)
    assert len(calls) == 2
    assert result["citations"] == [{"chunk_id": excerpts[0]["chunk_id"], "quote": "Stateless communication."}]
