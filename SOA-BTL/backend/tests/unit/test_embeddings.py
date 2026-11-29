"""Kiểm thử SDK embedding bằng HTTP giả lập trong bộ nhớ, không gọi mạng."""

import json

import httpx
import pytest

from student_assistant.integrations.embeddings import BATCH_SIZE, EmbeddingClient, EmbeddingError


MODEL = "text-embedding-3-small"
FAKE_KEY = "test-key-never-sent-to-network"
PRIVATE_TEXT = "Private course document content"


@pytest.fixture
def config():
    return {
        "EMBEDDING_PROVIDER": "openai",
        "EMBEDDING_API_KEY": FAKE_KEY,
        "EMBEDDING_MODEL": MODEL,
        "EMBEDDING_DIMENSIONS": 2,
        "AI_REQUEST_TIMEOUT_SECONDS": 3,
        "AI_MAX_RETRIES": 0,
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
        clients.append((client, http))
        return client, http

    yield create
    for client, http in clients:
        client.close()
        assert http.is_closed


def response(vectors, *, model=MODEL):
    return {
        "object": "list",
        "model": model,
        "data": [
            {"object": "embedding", "index": index, "embedding": vector}
            for index, vector in enumerate(vectors)
        ],
        "usage": {"prompt_tokens": 1, "total_tokens": 1},
    }


def assert_public_error(error, status, code):
    assert (error.value.status, error.value.code) == (status, code)
    assert FAKE_KEY not in str(error.value)
    assert PRIVATE_TEXT not in str(error.value)


def test_profile_and_request_payload(client_factory):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=response([[0.1, 0.2]]))

    client, _ = client_factory(handler)
    assert client.embedding_profile() == (MODEL, 2)
    assert client.embed_texts(["Kiến trúc hướng dịch vụ"], MODEL, 2) == [[0.1, 0.2]]
    request, = requests
    assert request.method == "POST"
    assert str(request.url) == "https://api.openai.com/v1/embeddings"
    assert request.headers["Authorization"] == f"Bearer {FAKE_KEY}"
    assert json.loads(request.content) == {
        "input": ["Kiến trúc hướng dịch vụ"],
        "model": MODEL,
        "dimensions": 2,
        "encoding_format": "float",
    }


@pytest.mark.parametrize(
    "setting,value",
    [
        ("EMBEDDING_PROVIDER", "unsupported"),
        ("EMBEDDING_API_KEY", " "),
        ("EMBEDDING_MODEL", "unknown-model"),
        ("EMBEDDING_DIMENSIONS", 0),
        ("EMBEDDING_DIMENSIONS", 1537),
        ("EMBEDDING_DIMENSIONS", True),
        ("EMBEDDING_DIMENSIONS", "2"),
        ("AI_REQUEST_TIMEOUT_SECONDS", 0),
        ("AI_REQUEST_TIMEOUT_SECONDS", float("nan")),
        ("AI_REQUEST_TIMEOUT_SECONDS", float("inf")),
        ("AI_REQUEST_TIMEOUT_SECONDS", True),
        ("AI_MAX_RETRIES", -1),
        ("AI_MAX_RETRIES", 11),
        ("AI_MAX_RETRIES", True),
    ],
)
def test_invalid_configuration_is_rejected(config, setting, value):
    with pytest.raises(EmbeddingError) as error:
        EmbeddingClient({**config, setting: value})
    assert_public_error(error, 503, "EMBEDDING_CONFIG_INVALID")


@pytest.mark.parametrize("model,dimensions", [("other-model", 2), (MODEL, 3), (MODEL, True)])
def test_profile_mismatch_never_calls_provider(client_factory, model, dimensions):
    def unexpected_request(_request):
        pytest.fail("Invalid profile must not reach the provider")

    client, _ = client_factory(unexpected_request)
    with pytest.raises(EmbeddingError) as error:
        client.embed_texts([PRIVATE_TEXT], model, dimensions)
    assert_public_error(error, 422, "EMBEDDING_PROFILE_MISMATCH")


@pytest.mark.parametrize("texts", [[], "text", ("text",), [None], [""], [" \n"], ["valid", 3]])
def test_invalid_input_never_calls_provider(client_factory, texts):
    def unexpected_request(_request):
        pytest.fail("Invalid input must not reach the provider")

    client, _ = client_factory(unexpected_request)
    with pytest.raises(EmbeddingError) as error:
        client.embed_texts(texts, MODEL, 2)
    assert_public_error(error, 422, "EMBEDDING_INPUT_INVALID")


def test_batching_and_response_indices_preserve_original_order(client_factory):
    texts = [f"text {index}" for index in range(BATCH_SIZE + 3)]
    batches = []

    def handler(request):
        inputs = json.loads(request.content)["input"]
        batches.append(inputs)
        payload = response([[float(text.split()[1]) + 1, 0.5] for text in inputs])
        payload["data"].reverse()
        return httpx.Response(200, json=payload)

    client, _ = client_factory(handler)
    vectors = client.embed_texts(texts, MODEL, 2)
    assert batches == [texts[:BATCH_SIZE], texts[BATCH_SIZE:]]
    assert vectors == [[float(index) + 1, 0.5] for index in range(len(texts))]


def malformed_response(case):
    payload = response([[0.1, 0.2], [0.3, 0.4]])
    if case == "count":
        payload["data"].pop()
    elif case == "dimensions":
        payload["data"][0]["embedding"] = [0.1]
    elif case == "duplicate-index":
        payload["data"][1]["index"] = 0
    elif case == "out-of-range-index":
        payload["data"][0]["index"] = 2
    elif case == "negative-index":
        payload["data"][0]["index"] = -1
    elif case == "missing-index":
        del payload["data"][0]["index"]
    elif case == "nan":
        payload["data"][0]["embedding"][0] = float("nan")
    elif case == "infinity":
        payload["data"][0]["embedding"][0] = float("inf")
    elif case == "huge-value":
        payload["data"][0]["embedding"][0] = 1e19
    elif case == "huge-integer":
        payload["data"][0]["embedding"][0] = 10**400
    elif case == "zero-vector":
        payload["data"][0]["embedding"] = [0, 0]
    elif case == "model":
        payload["model"] = "other-model"
    return payload


@pytest.mark.parametrize(
    "case",
    ["count", "dimensions", "duplicate-index", "out-of-range-index", "negative-index",
     "missing-index", "nan", "infinity", "huge-value", "huge-integer", "zero-vector", "model"],
)
def test_malformed_provider_vectors_are_rejected(client_factory, case):
    def handler(_request):
        # Tự mã hóa JSON để thử cả dữ liệu sai chứa NaN hoặc vô cực.
        return httpx.Response(
            200, content=json.dumps(malformed_response(case)),
            headers={"content-type": "application/json"},
        )

    client, _ = client_factory(handler)
    with pytest.raises(EmbeddingError) as error:
        client.embed_texts([PRIVATE_TEXT, "Second excerpt"], MODEL, 2)
    assert_public_error(error, 503, "EMBEDDING_RESPONSE_INVALID")


@pytest.mark.parametrize("body", [b'{"data":', b'\xff'])
def test_invalid_json_is_a_controlled_response_error(client_factory, body):
    def handler(_request):
        return httpx.Response(200, content=body, headers={"content-type": "application/json"})

    client, _ = client_factory(handler)
    with pytest.raises(EmbeddingError) as error:
        client.embed_texts([PRIVATE_TEXT], MODEL, 2)
    assert_public_error(error, 503, "EMBEDDING_RESPONSE_INVALID")


@pytest.mark.parametrize(
    "exception,status,code",
    [
        (httpx.ReadTimeout, 504, "EMBEDDING_TIMEOUT"),
        (httpx.ConnectError, 503, "EMBEDDING_UNAVAILABLE"),
    ],
)
def test_network_errors_do_not_expose_provider_details(client_factory, exception, status, code):
    def handler(request):
        raise exception(f"{FAKE_KEY}: {PRIVATE_TEXT}", request=request)

    client, _ = client_factory(handler)
    with pytest.raises(EmbeddingError) as error:
        client.embed_texts([PRIVATE_TEXT], MODEL, 2)
    assert_public_error(error, status, code)
    assert error.value.__suppress_context__


@pytest.mark.parametrize("status", [400, 413, 422, 401, 403, 429, 500, 503])
def test_http_errors_are_mapped_without_leaking_provider_body(client_factory, status):
    def handler(_request):
        return httpx.Response(status, json={"error": {"message": f"{FAKE_KEY}: {PRIVATE_TEXT}"}})

    client, _ = client_factory(handler)
    with pytest.raises(EmbeddingError) as error:
        client.embed_texts([PRIVATE_TEXT], MODEL, 2)
    if status in {400, 413, 422}:
        assert_public_error(error, 422, "EMBEDDING_INPUT_INVALID")
    else:
        assert_public_error(error, 503, "EMBEDDING_UNAVAILABLE")
    assert error.value.__suppress_context__


def test_sdk_retries_temporary_failure(client_factory):
    attempts = []

    def handler(request):
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(503, json={"error": {"message": "Temporary failure"}},
                                  headers={"retry-after-ms": "1"})
        return httpx.Response(200, json=response([[0.1, 0.2]]))

    client, _ = client_factory(handler, AI_MAX_RETRIES=1)
    assert client.embed_texts([PRIVATE_TEXT], MODEL, 2) == [[0.1, 0.2]]
    assert len(attempts) == 2


def test_sdk_does_not_retry_bad_request(client_factory):
    attempts = []

    def handler(request):
        attempts.append(request)
        return httpx.Response(400, json={"error": {"message": PRIVATE_TEXT}},
                              headers={"retry-after-ms": "1"})

    client, _ = client_factory(handler, AI_MAX_RETRIES=1)
    with pytest.raises(EmbeddingError) as error:
        client.embed_texts([PRIVATE_TEXT], MODEL, 2)
    assert_public_error(error, 422, "EMBEDDING_INPUT_INVALID")
    assert len(attempts) == 1


def test_close_releases_http_client(client_factory):
    client, http = client_factory(lambda _request: httpx.Response(200, json=response([[0.1, 0.2]])))
    assert not http.is_closed
    client.close()
    assert http.is_closed
