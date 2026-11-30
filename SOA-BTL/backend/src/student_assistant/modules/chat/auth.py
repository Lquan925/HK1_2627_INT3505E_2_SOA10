"""Bridge Kiên's shared token/consent checks into the ChatAuth interface."""

from uuid import UUID

from flask import current_app
from sqlalchemy.sql import ColumnElement

from ...errors import service_unavailable
from ...shared.auth import consent_clause, find_active_session


class ChatAuthAdapter:
    def authenticate(self, token: str) -> UUID | None:
        session = find_active_session(token)
        return None if session is None else session.id

    def consent_clause(self, owner_id: UUID, course_id: str, purpose: str) -> ColumnElement[bool]:
        return consent_clause(owner_id, "COURSE_DOCUMENTS", purpose, course_id)

    def can_access_course(self, owner_id: UUID, course_id: str) -> bool:
        return self._portal_access().can_access_course(owner_id, course_id) is True

    def can_access_source(self, owner_id: UUID, course_id: str, external_doc_id: str) -> bool:
        return self._portal_access().can_access_source(owner_id, course_id, external_doc_id) is True

    @staticmethod
    def _portal_access():
        verifier = current_app.config.get("PORTAL_ACCESS")
        if verifier is None:
            # Consent is not evidence of current Portal membership. GENERAL
            # never calls this method and needs no Portal integration.
            raise service_unavailable("Chưa cấu hình PORTAL_ACCESS để xác minh quyền môn và tài liệu Portal.")
        return verifier
