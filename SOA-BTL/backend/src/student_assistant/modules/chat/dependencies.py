"""Auth interface; factory supplies ChatAuthAdapter using shared Auth by default."""

from contextlib import contextmanager
from typing import Protocol
from uuid import UUID

from flask import current_app
from sqlalchemy.sql import ColumnElement

from ...integrations.llm import LLMClient
from ...integrations.embeddings import EmbeddingClient
from .errors import ChatError


class ChatAuth(Protocol):
    def authenticate(self, token: str) -> UUID | None:
        """Resolve an application token, never a caller-supplied owner ID."""
        ...

    def can_access_course(self, owner_id: UUID, course_id: str) -> bool:
        """Check authorized Portal course membership; not document consent."""
        ...

    def can_access_source(self, owner_id: UUID, course_id: str, external_doc_id: str) -> bool: ...

    def consent_clause(self, owner_id: UUID, course_id: str, purpose: str) -> ColumnElement[bool]:
        """Same document-consent interface as DocumentAuth, evaluated in SQL."""
        ...


def require_auth():
    adapter = current_app.config.get("CHAT_AUTH")
    if adapter is None:
        raise ChatError(503, "CHAT_DEPENDENCY_UNAVAILABLE", "Chưa cấu hình CHAT_AUTH.")
    return adapter


class ChatAI(Protocol):
    def answer_question(self, question: str, excerpts: list[dict], *,
                        history: list[dict], mode: str) -> dict: ...


class ChatEmbedding(Protocol):
    def embedding_profile(self) -> tuple[str, int]: ...
    def embed_texts(self, texts: list[str], model: str, dimensions: int) -> list[list[float]]: ...


@contextmanager
def question_embedding():
    """Use the same embedding client/profile as Documents without its adapters."""
    if "CHAT_EMBEDDING" in current_app.config:
        adapter = current_app.config["CHAT_EMBEDDING"]
        if adapter is None:
            raise ChatError(503, "CHAT_DEPENDENCY_UNAVAILABLE", "Chưa cấu hình CHAT_EMBEDDING.")
        yield adapter
    else:
        client = EmbeddingClient(current_app.config)
        try:
            yield client
        finally:
            client.close()


@contextmanager
def question_ai():
    """Create a request-owned client lazily; injected adapters remain caller-owned.

    Missing AI credentials affect question submission only. Non-AI Chat/Auth
    endpoints still work. Never log provider credentials or question payloads.
    """
    if "CHAT_AI" in current_app.config:
        adapter = current_app.config["CHAT_AI"]
        if adapter is None:
            raise ChatError(503, "CHAT_DEPENDENCY_UNAVAILABLE", "Chưa cấu hình CHAT_AI.")
        yield adapter
    else:
        client = LLMClient(current_app.config)
        try:
            yield client
        finally:
            client.close()
