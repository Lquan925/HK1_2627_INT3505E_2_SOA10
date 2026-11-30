"""Connect Documents to shared application sessions, consent and Portal access."""

from uuid import UUID

from sqlalchemy.sql import ColumnElement

from ...integrations.portal import require_portal_access
from ...shared.auth import consent_clause, find_active_session, is_active_session


class DocumentAuthAdapter:
    def authenticate(self, token: str | None) -> UUID | None:
        session = find_active_session(token)
        return None if session is None else session.id

    def is_active(self, owner_id: UUID) -> bool:
        return is_active_session(owner_id)

    def consent_clause(
        self, owner_id: UUID, course_id: str | ColumnElement[str], purpose: str | None,
    ) -> ColumnElement[bool]:
        # None purpose supports metadata listing; content uses an exact purpose.
        return consent_clause(owner_id, "COURSE_DOCUMENTS", purpose, course_id)

    def can_access_source(self, owner_id: UUID, course_id: str, external_doc_id: str) -> bool:
        verifier = require_portal_access()
        return (verifier.can_access_course(owner_id, course_id) is True
                and verifier.can_access_source(owner_id, course_id, external_doc_id) is True)
