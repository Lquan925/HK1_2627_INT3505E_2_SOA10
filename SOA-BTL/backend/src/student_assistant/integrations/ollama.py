"""Native local Ollama transport; shared callers still validate output/citations."""

import json
from copy import deepcopy
from math import isfinite
from urllib.parse import urlsplit

import httpx


def settings(config, model_field, error_type):
    url = config.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    model = config.get(model_field)
    timeout = config.get("AI_REQUEST_TIMEOUT_SECONDS", 120)
    context = config.get("OLLAMA_CONTEXT_LENGTH", 8192)
    try:
        parsed = urlsplit(url)
        valid = (parsed.scheme in ("http", "https") and parsed.hostname
                 and parsed.username is None and parsed.password is None
                 and not parsed.query and not parsed.fragment)
    except (TypeError, ValueError):
        valid = False
    if (not valid or not isinstance(model, str) or not model.strip()
        or type(timeout) not in (int, float) or not isfinite(timeout) or timeout <= 0
        or type(context) is not int or not 512 <= context <= 131072):
        raise error_type(503, "OLLAMA_CONFIG_INVALID", "Cấu hình Ollama không hợp lệ.")
    return url.rstrip("/"), model.strip(), timeout, context


def post(client, url, payload, error_type):
    try:
        response = client.post(url, json=payload)
        if response.status_code != 200:
            code = "OLLAMA_MODEL_UNAVAILABLE" if response.status_code == 404 else "OLLAMA_UNAVAILABLE"
            raise error_type(503, code, "Kiểm tra Ollama đang chạy và model đã được tải.")
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError
        return result
    except httpx.TimeoutException:
        raise error_type(504, "OLLAMA_TIMEOUT", "Ollama xử lý quá thời gian; thử câu hỏi ngắn hơn.") from None
    except httpx.RequestError:
        raise error_type(503, "OLLAMA_UNAVAILABLE", "Không kết nối được Ollama.") from None
    except (ValueError, RecursionError):
        raise error_type(503, "OLLAMA_RESPONSE_INVALID", "Phản hồi Ollama không hợp lệ.") from None


def generate(client, url, model, context, instructions, schema, payload, error_type):
    schema = deepcopy(schema)
    if "mode" in payload:
        properties = schema["properties"]
        general = payload["mode"] == "GENERAL"
        properties["has_external_knowledge"] = {"type": "boolean", "enum": [general]}
        properties["external_knowledge_note"] = ({"type": "string", "minLength": 1}
                                                 if general else {"type": "null"})
        if general:
            properties["citations"]["maxItems"] = 0
    if payload.get("excerpts"):
        schema["properties"]["citations"]["items"]["properties"]["chunk_id"]["enum"] = [
            item["chunk_id"] for item in payload["excerpts"]]
    content = json.dumps(payload, ensure_ascii=False)
    # Conservative byte budget prevents silent context truncation. Reserve room
    # for role delimiters and the bounded generated answer on small CPU setups.
    if len(instructions.encode("utf-8")) + len(content.encode("utf-8")) > context - 1280:
        raise error_type(422, "OLLAMA_CONTEXT_TOO_LARGE", "Ngữ cảnh quá dài; giảm tài liệu/lịch sử hoặc tăng OLLAMA_CONTEXT_LENGTH.")
    result = post(client, url + "/api/chat", {
        "model": model, "stream": False, "think": False, "format": schema,
        "messages": [{"role": "system", "content": instructions},
                     {"role": "user", "content": content}],
        "options": {"temperature": 0, "num_predict": 1024, "num_ctx": context},
    }, error_type)
    if result.get("done") is not True or result.get("done_reason") != "stop":
        raise error_type(503, "OLLAMA_RESPONSE_INCOMPLETE", "Ollama chưa hoàn thành câu trả lời.")
    message = result.get("message")
    if not isinstance(message, dict) or message.get("role") != "assistant":
        raise error_type(503, "OLLAMA_RESPONSE_INVALID", "Phản hồi Ollama không hợp lệ.")
    try:
        content = message["content"]
        if not isinstance(content, str) or len(content) > 100000:
            raise ValueError
        answer = json.loads(content)
        if not isinstance(answer, dict):
            raise ValueError
        return answer
    except (ValueError, KeyError, RecursionError):
        raise error_type(503, "OLLAMA_RESPONSE_INVALID", "Ollama không trả JSON hợp lệ.") from None


def embed(client, url, model, dimensions, texts, error_type):
    result = post(client, url + "/api/embed", {
        "model": model, "input": texts, "truncate": False, "dimensions": dimensions,
    }, error_type)
    vectors = result.get("embeddings")
    if (not isinstance(vectors, list) or len(vectors) != len(texts)
        or any(not isinstance(vector, list) or len(vector) != dimensions
               or not all(type(v) in (int, float) and abs(v) <= 1e18 and isfinite(v) for v in vector)
               or not any(abs(v) >= 1e-18 for v in vector) for vector in vectors)):
        raise error_type(503, "EMBEDDING_RESPONSE_INVALID", "Vector Ollama không đúng cấu hình.")
    return vectors
