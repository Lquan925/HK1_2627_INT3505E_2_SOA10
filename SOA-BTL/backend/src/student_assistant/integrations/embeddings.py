"""Tạo vector cho tài liệu và câu hỏi; service gọi client chịu trách nhiệm kiểm tra quyền."""

from collections.abc import Mapping
from json import JSONDecodeError
from math import hypot, isfinite
from typing import Any

import httpx
from openai import (
    APIConnectionError,
    APIResponseValidationError,
    APIStatusError,
    APITimeoutError,
    OpenAI,
)


# Mỗi nhóm 32 văn bản vẫn nằm trong tổng giới hạn token nếu từng văn bản hợp lệ.
BATCH_SIZE = 32
MODEL_DIMENSIONS = {"text-embedding-3-small": 1536, "text-embedding-3-large": 3072}
GEMINI_MODEL_DIMENSIONS = {"gemini-embedding-001": 3072}


class EmbeddingError(Exception):
    """Lỗi để tầng gọi xử lý, không chứa phản hồi gốc, API key hay văn bản đầu vào.

    Adapter Documents/Chat sẽ chuyển lỗi này sang loại lỗi nghiệp vụ tương ứng.
    """

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


def configuration_error():
    return EmbeddingError(503, "EMBEDDING_CONFIG_INVALID", "Cấu hình dịch vụ embedding chưa hợp lệ.")


def invalid_response():
    return EmbeddingError(503, "EMBEDDING_RESPONSE_INVALID", "Dịch vụ embedding trả về vector không hợp lệ.")


class EmbeddingClient:
    """Dùng OpenAI, Gemini hoặc Ollama để tạo embedding trong giao diện DocumentAI.

    Khởi tạo một lần từ cấu hình ứng dụng, dùng chung khi lập chỉ mục và tìm kiếm.
    Client mới đảm nhiệm embedding; adapter DOCUMENT_AI đầy đủ còn cần tóm tắt.
    """

    def __init__(self, config: Mapping[str, Any], *, http_client: httpx.Client | None = None):
        self._local = config.get("EMBEDDING_PROVIDER") == "ollama"
        self._gemini = config.get("EMBEDDING_PROVIDER") == "gemini"
        if self._gemini:
            from .gemini import settings
            self._key, self._model, timeout, self._retries = settings(
                config, "EMBEDDING_MODEL", "EMBEDDING_API_KEY", "EMBEDDING", EmbeddingError,
            )
            self._dimensions = config.get("EMBEDDING_DIMENSIONS", 1536)
            if (self._model not in GEMINI_MODEL_DIMENSIONS
                or type(self._dimensions) is not int
                or not 1 <= self._dimensions <= GEMINI_MODEL_DIMENSIONS[self._model]):
                raise configuration_error()
            self._client = http_client if http_client is not None else httpx.Client(timeout=timeout, follow_redirects=False)
            return
        if self._local:
            from .ollama import settings
            self._url, self._model, timeout, _ = settings(config, "EMBEDDING_MODEL", EmbeddingError)
            self._dimensions = config.get("EMBEDDING_DIMENSIONS")
            if type(self._dimensions) is not int or not 1 <= self._dimensions <= 16000:
                raise configuration_error()
            self._client = http_client if http_client is not None else httpx.Client(timeout=timeout, follow_redirects=False)
            return
        provider = config.get("EMBEDDING_PROVIDER")
        api_key = config.get("EMBEDDING_API_KEY")
        model = config.get("EMBEDDING_MODEL")
        dimensions = config.get("EMBEDDING_DIMENSIONS", 1536)
        timeout = config.get("AI_REQUEST_TIMEOUT_SECONDS", 30)
        retries = config.get("AI_MAX_RETRIES", 2)
        if (
            provider != "openai"
            or not isinstance(api_key, str) or not api_key.strip()
            or not isinstance(model, str) or model not in MODEL_DIMENSIONS
            or type(dimensions) is not int or not 1 <= dimensions <= MODEL_DIMENSIONS[model]
            or type(timeout) not in {float, int} or not isfinite(timeout) or timeout <= 0
            or type(retries) is not int or not 0 <= retries <= 10
        ):
            raise configuration_error()
        self._model = model
        self._dimensions = dimensions
        self._client = OpenAI(
            api_key=api_key.strip(),
            base_url="https://api.openai.com/v1",
            timeout=timeout,
            max_retries=retries,
            http_client=http_client,
        )

    def embedding_profile(self) -> tuple[str, int]:
        """Trả về tên model và số chiều để lưu cùng từng vector tài liệu."""
        return self._model, self._dimensions

    def embed_texts(self, texts: list[str], model: str, dimensions: int) -> list[list[float]]:
        """Tạo một vector cho mỗi văn bản đã được cấp quyền, giữ đúng thứ tự đầu vào."""
        if model != self._model or type(dimensions) is not int or dimensions != self._dimensions:
            raise EmbeddingError(
                422, "EMBEDDING_PROFILE_MISMATCH", "Model hoặc số chiều không khớp cấu hình embedding.",
            )
        if not isinstance(texts, list) or not texts or any(
            not isinstance(text, str) or not text.strip() for text in texts
        ):
            raise EmbeddingError(422, "EMBEDDING_INPUT_INVALID", "Cần cung cấp danh sách văn bản không rỗng.")

        vectors = []
        for start in range(0, len(texts), BATCH_SIZE):
            batch = texts[start:start + BATCH_SIZE]
            if self._local:
                from .ollama import embed
                vectors.extend(embed(self._client, self._url, self._model, dimensions, batch, EmbeddingError))
                continue
            if self._gemini:
                from .gemini import post
                response = post(self._client, model, "batchEmbedContents", self._key, {
                    "requests": [{
                        "model": f"models/{model}", "content": {"parts": [{"text": text}]},
                        "outputDimensionality": dimensions,
                    } for text in batch],
                }, self._retries, "EMBEDDING", EmbeddingError)
                vectors.extend(self._gemini_vectors(response, len(batch)))
                continue
            try:
                response = self._client.embeddings.create(
                    input=batch, model=model, dimensions=dimensions, encoding_format="float",
                )
            except APITimeoutError:
                raise EmbeddingError(504, "EMBEDDING_TIMEOUT", "Dịch vụ embedding phản hồi quá thời gian.") from None
            except APIConnectionError:
                raise EmbeddingError(503, "EMBEDDING_UNAVAILABLE", "Không kết nối được dịch vụ embedding.") from None
            except (APIResponseValidationError, JSONDecodeError, UnicodeDecodeError, OverflowError):
                raise invalid_response() from None
            except APIStatusError as error:
                if error.status_code in {400, 413, 422}:
                    raise EmbeddingError(
                        422, "EMBEDDING_INPUT_INVALID", "Văn bản vượt giới hạn hoặc không được dịch vụ embedding chấp nhận.",
                    ) from None
                raise EmbeddingError(
                    503, "EMBEDDING_UNAVAILABLE", "Dịch vụ embedding chưa sẵn sàng. Hãy kiểm tra cấu hình hoặc thử lại sau.",
                ) from None
            vectors.extend(self._ordered_vectors(response, len(batch)))
        return vectors

    def _gemini_vectors(self, response: dict, count: int) -> list[list[float]]:
        # Gemini returns one vector per request, in request order.
        items = response.get("embeddings")
        if not isinstance(items, list) or len(items) != count:
            raise invalid_response()
        vectors = []
        for item in items:
            vector = item.get("values") if isinstance(item, dict) else None
            if (not isinstance(vector, list) or len(vector) != self._dimensions
                or not all(type(value) in {float, int} and abs(value) <= 1e18 and isfinite(value) for value in vector)
                or not any(abs(value) >= 1e-18 for value in vector)):
                raise invalid_response()
            vector = [float(value) for value in vector]
            # Embedding 001 requires manual normalization below 3072 dimensions.
            if self._dimensions < GEMINI_MODEL_DIMENSIONS[self._model]:
                norm = hypot(*vector)
                vector = [value / norm for value in vector]
            vectors.append(vector)
        return vectors

    def _ordered_vectors(self, response, count: int) -> list[list[float]]:
        # Xếp kết quả theo trường index, vì provider có thể trả vector sai thứ tự.
        items = getattr(response, "data", None)
        if getattr(response, "model", None) != self._model or not isinstance(items, list) or len(items) != count:
            raise invalid_response()
        ordered = [None] * count
        for item in items:
            index = getattr(item, "index", None)
            vector = getattr(item, "embedding", None)
            if (
                type(index) is not int or not 0 <= index < count or ordered[index] is not None
                or not isinstance(vector, list) or len(vector) != self._dimensions
                or not all(type(value) in {float, int} and abs(value) <= 1e18 and isfinite(value) for value in vector)
                or not any(abs(value) >= 1e-18 for value in vector)
            ):
                raise invalid_response()
            ordered[index] = [float(value) for value in vector]
        return ordered

    def close(self) -> None:
        """Đóng các kết nối HTTP khi ứng dụng ngừng sử dụng client."""
        self._client.close()
