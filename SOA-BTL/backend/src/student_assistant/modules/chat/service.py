"""Chat session lifecycle and permission-aware history; no LLM calls yet."""

from uuid import UUID

import sqlalchemy as sa

from ...extensions import db
from . import repository, schemas
from .dependencies import require_auth
from .errors import ChatError, access_denied, invalid_session


def authenticate(token):
    if not isinstance(token, str) or not token.strip() or len(token) > 4096:
        raise invalid_session()
    owner_id = require_auth().authenticate(token)
    if not isinstance(owner_id, UUID) or not repository.active_owner(owner_id):
        raise invalid_session()
    return owner_id


def require_active(owner_id):
    if not repository.active_owner(owner_id):
        raise invalid_session()


def require_course(owner_id, course_id):
    if require_auth().can_access_course(owner_id, course_id) is not True:
        raise access_denied()


def create_session(owner_id, values):
    if values["mode"] == "COURSE_CONTEXT":
        require_course(owner_id, values["course_id"])
    require_active(owner_id)
    session = repository.create_session(owner_id, **values)
    result = schemas.session_response(session)
    db.session.commit()
    return result


def list_sessions(owner_id, filters):
    # Listing metadata does not read messages or require document consent.
    return [schemas.session_response(session) for session in repository.list_sessions(owner_id, **filters)]


def require_history_access(owner_id, session):
    if session.mode == "COURSE_CONTEXT":
        require_course(owner_id, session.course_id)
    sources = repository.history_sources(owner_id, session.id)
    for document, purpose, access_status in sources:
        if (
            session.mode == "GENERAL" or document.client_session_id != owner_id
            or (session.mode == "COURSE_CONTEXT" and document.course_id != session.course_id)
            or access_status != "ALLOWED"
        ):
            raise access_denied()
        auth = require_auth()
        if db.session.scalar(sa.select(auth.consent_clause(owner_id, document.course_id, purpose))) is not True:
            raise access_denied()
        if auth.can_access_source(owner_id, document.course_id, document.external_doc_id) is not True:
            raise access_denied()
    require_active(owner_id)
    return {(document.id, purpose) for document, purpose, _ in sources}


def list_messages(owner_id, session_id, page):
    session = repository.get_session(owner_id, session_id)
    if session is None:
        # Same response for missing sessions and sessions owned by someone else.
        raise ChatError(404, "CHAT_SESSION_NOT_FOUND", "Không tìm thấy phiên hội thoại.")
    sources = require_history_access(owner_id, session)
    messages = repository.list_messages(owner_id, session_id, **page)
    messages_by_id = {message.id: message for message in messages}
    by_message = {message.id: [] for message in messages}
    for citation, document_id in repository.citations(owner_id, session_id, list(by_message)):
        message = messages_by_id[citation.message_id]
        purpose = "DOCUMENT_SUMMARY" if message.message_type == "SUMMARY" else "KNOWLEDGE_QA"
        if (document_id, purpose) not in sources:
            raise access_denied()
        by_message[citation.message_id].append({
            "chunk_id": str(citation.chunk_id), "document_id": str(document_id),
            "document_title": citation.document_title_snapshot,
            "quoted_snippet": citation.quoted_snippet, "location_label": citation.location_label,
        })
    return [schemas.message_response(message, by_message[message.id]) for message in messages]
