"""Connect Documents to the same configured AI clients used by Chat.

The adapter holds no credentials or network clients. Each operation creates its
own client lazily and closes it before returning, including on provider errors.
"""

from flask import current_app

from ...integrations.embeddings import EmbeddingClient, EmbeddingError
from ...integrations.llm import LLMClient, LLMError
from .errors import DocumentError


class DocumentAIAdapter:
    """Implement DocumentAI without making startup depend on AI credentials."""

    @staticmethod
    def _call(client_type, method, *args):
        try:
            client = client_type(current_app.config)
            try:
                return getattr(client, method)(*args)
            finally:
                client.close()
        except (EmbeddingError, LLMError) as error:
            # Integration errors already carry a safe message without provider
            # payloads, keys or source text. Preserve it for the API handler.
            raise DocumentError(error.status, error.code, str(error)) from None

    def embedding_profile(self) -> tuple[str, int]:
        return self._call(EmbeddingClient, "embedding_profile")

    def embed_texts(self, texts: list[str], model: str, dimensions: int) -> list[list[float]]:
        return self._call(EmbeddingClient, "embed_texts", texts, model, dimensions)

    def summarize_excerpts(self, excerpts: list[dict], detail_level: str, topic: str | None = None) -> dict:
        return self._call(LLMClient, "summarize_excerpts", excerpts, detail_level, topic)
