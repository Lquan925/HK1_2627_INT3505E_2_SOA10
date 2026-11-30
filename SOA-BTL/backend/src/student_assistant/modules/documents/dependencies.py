"""Interfaces that Documents consumes from Auth, AI and Chat.

Factory supplies DOCUMENT_AUTH and DOCUMENT_AI using shared Auth/AI clients.
Explicit config overrides are preserved. DOCUMENT_CHAT is a separate dependency
for summarization/history; these interfaces contain no provider implementations.
"""

from typing import Protocol, Sequence
from uuid import UUID

from flask import current_app
from sqlalchemy.sql import ColumnElement

from .errors import DocumentError


class DocumentAuth(Protocol):
    def authenticate(self, token: str | None) -> UUID | None: ...
    def is_active(self, owner_id: UUID) -> bool: ...
    def can_access_source(self, owner_id: UUID, course_id: str, external_doc_id: str) -> bool: ...

    def consent_clause(
        self, owner_id: UUID, course_id: str | ColumnElement[str], purpose: str | None,
    ) -> ColumnElement[bool]:
        """Check current document consent. None matches any document purpose."""
        ...


class DocumentAI(Protocol):
    def embedding_profile(self) -> tuple[str, int]: ...
    def embed_texts(self, texts: list[str], model: str, dimensions: int) -> Sequence[Sequence[float]]: ...
    def summarize_excerpts(self, excerpts: list[dict], detail_level: str, topic: str | None) -> dict: ...


class DocumentChat(Protocol):
    def validate_summary_session(
        self, owner_id: UUID, session_id: UUID, mode: str, course_id: str | None,
    ) -> None:
        """Reject a session outside the owner's scope with a DocumentError."""
        ...

    def save_summary(
        self, *, owner_id: UUID, session_id: UUID | None, mode: str, course_id: str | None,
        summary: str, is_partial_content: bool, coverage_note: str,
        source_revisions: dict[UUID, str | None], citations: list[dict],
    ) -> tuple[UUID, UUID]:
        """Flush the summary and return (session_id, message_id) without committing."""
        ...

    def summary_citation_title(self, owner_id: UUID, document_id: UUID, chunk_id: UUID) -> str | None: ...


def require_dependency(name):
    adapter = current_app.config.get(name)
    if adapter is None:
        raise DocumentError(503, "DOCUMENT_DEPENDENCY_UNAVAILABLE", f"Chưa cấu hình {name}.")
    return adapter
