"""Gemini embedding transport and vector validation, without real API calls."""

import json
from math import hypot

import httpx
import pytest

from student_assistant.integrations.embeddings import BATCH_SIZE, EmbeddingClient, EmbeddingError


MODEL = "gemini-embedding-001"
FAKE_KEY = "test-gemini-secret-never-sent-to-network"
PRIVATE_TEXT = "Private student course excerpt"


@pytest.fixture
def config():
    return {
        "EMBEDDING_PROVIDER": "gemini", "EMBEDDING_API_KEY": FAKE_KEY,
        "EMBEDDING_MODEL": MODEL, "EMBEDDING_DIMENSIONS": 2,
        "AI_REQUEST_TIMEOUT_SECONDS": 3, "AI_MAX_RETRIES": 0,
    }


@pytest.fixture
def client_factory(config):
    clients = []

    def create(handler, **settings):
        http = httpx.Client(transport=httpx.MockTransport(handler))
        try:
            client = EmbeddingClient({**config, **settings}, http_client=http)
        except Exception:
            http.close()
            raise
        clients.append(client)
        return client, http

    yield create
    for client in clients:
        client.close()


def result(vectors):
    return {"embeddings": [{"values": vector} for vector in vectors]}


def test_native_batch_request_preserves_order_and_normalizes_vectors(client_factory):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=result([[3, 4], [-5, 12]]))

    client, _ = client_factory(handler)
    assert client.embedding_profile() == (MODEL, 2)
    vectors = client.embed_texts([PRIVATE_TEXT, "Kiến trúc hướng dịch vụ"], MODEL, 2)
    assert vectors[0] == pytest.approx([0.6, 0.8])
    assert vectors[1] == pytest.approx([-5 / 13, 12 / 13])
    assert all(hypot(*vector) == pytest.approx(1) for vector in vectors)
    request, = requests
    assert request.method == "POST"
    assert str(request.url) == f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:batchEmbedContents"
    assert request.headers["x-goog-api-key"] == FAKE_KEY
    assert FAKE_KEY not in str(request.url)
    assert json.loads(request.content) == {
        "requests": [{
            "model": f"models/{MODEL}", "content": {"parts": [{"text": text}]},
            "outputDimensionality": 2,
        } for text in [PRIVATE_TEXT, "Kiến trúc hướng dịch vụ"]],
    }


def test_multiple_batches_return_one_vector_per_input_in_order(client_factory):
    texts = [str(index) for index in range(BATCH_SIZE + 2)]
    batches = []

    def handler(request):
        items = json.loads(request.content)["requests"]
        batch = [item["content"]["parts"][0]["text"] for item in items]
        batches.append(batch)
        return httpx.Response(200, json=result([[int(text) + 1, 1] for text in batch]))

    client, _ = client_factory(handler)
    vectors = client.embed_texts(texts, MODEL, 2)
    assert batches == [texts[:BATCH_SIZE], texts[BATCH_SIZE:]]
    for index, vector in enumerate(vectors):
        norm = hypot(index + 1, 1)
        assert vector == pytest.approx([(index + 1) / norm, 1 / norm])


def test_default_dimensions_remain_compatible_with_existing_database(config, client_factory):
    config.pop("EMBEDDING_DIMENSIONS")
    client, _ = client_factory(lambda _: httpx.Response(200, json=result([[1.0] * 1536])))
    assert client.embedding_profile() == (MODEL, 1536)
    vector, = client.embed_texts([PRIVATE_TEXT], MODEL, 1536)
    assert len(vector) == 1536 and hypot(*vector) == pytest.approx(1)


@pytest.mark.parametrize("setting,value", [
    ("EMBEDDING_MODEL", "text-embedding-3-small"),
    ("EMBEDDING_MODEL", "../other-model"),
    ("EMBEDDING_DIMENSIONS", 0), ("EMBEDDING_DIMENSIONS", 3073),
    ("EMBEDDING_DIMENSIONS", True), ("EMBEDDING_DIMENSIONS", "1536"),
    ("EMBEDDING_API_KEY", ""), ("EMBEDDING_API_KEY", "test\nkey"),
])
def test_invalid_gemini_configuration_fails_before_network(config, setting, value):
    with pytest.raises(EmbeddingError) as error:
        EmbeddingClient({**config, setting: value})
    assert (error.value.status, error.value.code) == (503, "EMBEDDING_CONFIG_INVALID")


@pytest.mark.parametrize("payload", [
    {}, {"embeddings": None}, {"embeddings": []}, {"embeddings": [None]},
    {"embeddings": [{}]}, result([[1]]), result([[1, 2], [3, 4]]),
    result([[0, 0]]), result([[True, 1]]), result([["1", 2]]),
    result([[float("nan"), 1]]), result([[float("inf"), 1]]),
    result([[10**400, 1]]), result([[1e19, 1]]),
])
def test_malformed_vectors_fail_with_safe_error(client_factory, payload):
    client, _ = client_factory(lambda _: httpx.Response(200, content=json.dumps(payload)))
    with pytest.raises(EmbeddingError) as error:
        client.embed_texts([PRIVATE_TEXT], MODEL, 2)
    assert (error.value.status, error.value.code) == (503, "EMBEDDING_RESPONSE_INVALID")
    assert FAKE_KEY not in str(error.value) and PRIVATE_TEXT not in str(error.value)


@pytest.mark.parametrize("status,expected_status,code", [
    (400, 422, "EMBEDDING_INPUT_INVALID"),
    (401, 503, "EMBEDDING_UNAVAILABLE"),
    (403, 503, "EMBEDDING_UNAVAILABLE"),
    (429, 503, "EMBEDDING_UNAVAILABLE"),
    (503, 503, "EMBEDDING_UNAVAILABLE"),
])
def test_provider_error_body_does_not_leak_into_public_errors(client_factory, status, expected_status, code):
    client, _ = client_factory(lambda _: httpx.Response(status, json={
        "error": {"message": f"{FAKE_KEY}: {PRIVATE_TEXT}"},
    }))
    with pytest.raises(EmbeddingError) as error:
        client.embed_texts([PRIVATE_TEXT], MODEL, 2)
    assert (error.value.status, error.value.code) == (expected_status, code)
    assert FAKE_KEY not in str(error.value) and PRIVATE_TEXT not in str(error.value)


def test_profile_mismatch_makes_no_request(client_factory):
    def unexpected(_request):
        pytest.fail("Profile mismatch must not call Gemini")

    client, _ = client_factory(unexpected)
    with pytest.raises(EmbeddingError) as error:
        client.embed_texts([PRIVATE_TEXT], MODEL, 1536)
    assert error.value.code == "EMBEDDING_PROFILE_MISMATCH"


def test_close_releases_http_client(client_factory):
    client, http = client_factory(lambda _: httpx.Response(200, json=result([[3, 4]])))
    assert not http.is_closed
    client.close()
    assert http.is_closed
