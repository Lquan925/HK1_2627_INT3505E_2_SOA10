"""Auth interface; factory supplies ChatAuthAdapter using shared Auth by default."""

from typing import Protocol
from uuid import UUID

from flask import current_app
from sqlalchemy.sql import ColumnElement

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
