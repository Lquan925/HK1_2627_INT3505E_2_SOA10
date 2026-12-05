"""Native Gemini REST transport; callers validate business output and citations."""

import json
from math import isfinite
import re
import time

import httpx


BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"


def settings(config, model_field, key_field, prefix, error_type):
    key = config.get(key_field)
    model = config.get(model_field)
    timeout = config.get("AI_REQUEST_TIMEOUT_SECONDS", 30)
    retries = config.get("AI_MAX_RETRIES", 2)
    if (
        not isinstance(key, str) or not key.strip() or len(key) > 4096
        or any(not 33 <= ord(char) <= 126 for char in key.strip())
        or not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}", model)
        or type(timeout) not in (int, float) or not isfinite(timeout) or timeout <= 0
        or type(retries) is not int or not 0 <= retries <= 10
    ):
        raise error_type(503, f"{prefix}_CONFIG_INVALID", "Cấu hình Gemini chưa hợp lệ.")
    return key.strip(), model, timeout, retries


def post(client, model, action, key, payload, retries, prefix, error_type):
    """Bound retries and expose only safe diagnostics, never provider bodies/keys."""
    for attempt in range(retries + 1):
        try:
            response = client.post(
                f"{BASE_URL}/{model}:{action}", json=payload,
                headers={"x-goog-api-key": key}, follow_redirects=False,
            )
        except httpx.TimeoutException:
            if attempt < retries:
                time.sleep(min(0.5 * 2 ** attempt, 4))
                continue
            raise error_type(504, f"{prefix}_TIMEOUT", "Gemini phản hồi quá thời gian.") from None
        except httpx.RequestError:
            if attempt < retries:
                time.sleep(min(0.5 * 2 ** attempt, 4))
                continue
            raise error_type(503, f"{prefix}_UNAVAILABLE", "Không kết nối được Gemini.") from None
        if response.status_code == 200:
            try:
                result = response.json()
                if not isinstance(result, dict):
                    raise ValueError
                return result
            except (ValueError, UnicodeError, RecursionError):
                raise error_type(503, f"{prefix}_RESPONSE_INVALID", "Phản hồi Gemini không hợp lệ.") from None
        if (response.status_code in (408, 429) or response.status_code >= 500) and attempt < retries:
            time.sleep(min(0.5 * 2 ** attempt, 4))
            continue
        if response.status_code in (400, 413, 422):
            failure = error_type(422, f"{prefix}_INPUT_INVALID", "Gemini không chấp nhận dữ liệu hoặc cấu hình yêu cầu.")
        else:
            failure = error_type(503, f"{prefix}_UNAVAILABLE", "Gemini chưa sẵn sàng. Kiểm tra API key, model và hạn mức rồi thử lại.")
        failure.provider_status = response.status_code
        failure.provider_code = {
            401: "invalid_api_key", 403: "permission_denied", 404: "model_not_found",
            429: "rate_limit_exceeded",
        }.get(response.status_code)
        raise failure from None


def generate(client, model, key, retries, instructions, schema, payload, max_tokens, error_type):
    result = post(client, model, "generateContent", key, {
        "systemInstruction": {"parts": [{"text": instructions}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps(payload, ensure_ascii=False)}]}],
        "generationConfig": {
            "responseMimeType": "application/json", "responseJsonSchema": schema,
            "candidateCount": 1, "maxOutputTokens": max_tokens,
        },
    }, retries, "LLM", error_type)
    feedback = result.get("promptFeedback", {})
    if not isinstance(feedback, dict):
        raise error_type(503, "LLM_RESPONSE_INVALID", "Phản hồi Gemini không hợp lệ.")
    if feedback.get("blockReason") not in (None, "BLOCK_REASON_UNSPECIFIED"):
        raise error_type(422, "LLM_REFUSED", "Gemini không thể xử lý yêu cầu này.")
    candidates = result.get("candidates")
    if not isinstance(candidates, list) or len(candidates) != 1 or not isinstance(candidates[0], dict):
        raise error_type(503, "LLM_RESPONSE_INVALID", "Phản hồi Gemini không hợp lệ.")
    candidate = candidates[0]
    reason = candidate.get("finishReason")
    if reason == "MAX_TOKENS":
        raise error_type(503, "LLM_RESPONSE_INCOMPLETE", "Gemini chưa tạo xong phản hồi. Hãy thử lại.")
    if reason in ("SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"):
        raise error_type(422, "LLM_REFUSED", "Gemini không thể xử lý yêu cầu này.")
    content = candidate.get("content")
    if reason != "STOP" or not isinstance(content, dict) or content.get("role") != "model":
        raise error_type(503, "LLM_RESPONSE_INVALID", "Phản hồi Gemini không hợp lệ.")
    parts = content.get("parts")
    if not isinstance(parts, list) or not parts:
        raise error_type(503, "LLM_RESPONSE_INVALID", "Phản hồi Gemini không hợp lệ.")
    texts = []
    for part in parts:
        if (
            not isinstance(part, dict) or not isinstance(part.get("text"), str)
            or set(part) - {"text", "thought", "thoughtSignature"}
            or ("thought" in part and type(part["thought"]) is not bool)
        ):
            raise error_type(503, "LLM_RESPONSE_INVALID", "Phản hồi Gemini không hợp lệ.")
        if part.get("thought") is not True:
            texts.append(part["text"])
    try:
        text = "".join(texts)
        if not text.strip() or len(text) > 100_000:
            raise ValueError
        answer = json.loads(text)
        if not isinstance(answer, dict):
            raise ValueError
        return answer
    except (ValueError, RecursionError):
        raise error_type(503, "LLM_RESPONSE_INVALID", "Gemini không trả JSON hợp lệ.") from None
