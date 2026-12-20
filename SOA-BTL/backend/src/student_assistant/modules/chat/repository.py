"""Persist chat data; scope every history query to its authenticated owner."""

from datetime import datetime, timezone
from uuid import UUID

import sqlalchemy as sa

from ...extensions import db
from ..auth.models import ClientSession
from ..documents.models import Document, DocumentAccess, DocumentChunk
from .errors import ChatError
from .models import ChatCitation, ChatMessage, ChatSession, MessageDocument


def active_owner(owner_id):
    return db.session.scalar(sa.select(ClientSession.id).where(
        ClientSession.id == owner_id, ClientSession.revoked_at.is_(None),
        ClientSession.expires_at > sa.func.now(),
    )) is not None


def owned_sessions(owner_id):
    return sa.select(ChatSession).where(ChatSession.client_session_id == owner_id)


def get_session(owner_id, session_id, *, lock=False):
    statement = owned_sessions(owner_id).where(ChatSession.id == session_id).execution_options(
        populate_existing=True,
    )
    if lock:
        statement = statement.with_for_update(of=ChatSession)
    return db.session.scalar(statement)


def create_session(owner_id, *, mode, course_id, course_name):
    session = ChatSession(client_session_id=owner_id, mode=mode, course_id=course_id, course_name=course_name)
    db.session.add(session)
    db.session.flush()
    return session


def list_sessions(owner_id, *, course_id, mode, limit, offset):
    statement = owned_sessions(owner_id)
    if course_id is not None:
        statement = statement.where(ChatSession.course_id == course_id)
    if mode is not None:
        statement = statement.where(ChatSession.mode == mode)
    return db.session.scalars(statement.order_by(
        ChatSession.created_at.desc(), ChatSession.id.asc(),
    ).limit(limit).offset(offset)).all()


def count_sessions(owner_id, *, course_id, mode) -> int:
    statement = (
        sa.select(sa.func.count())
        .select_from(ChatSession)
        .where(ChatSession.client_session_id == owner_id)
    )
    if course_id is not None:
        statement = statement.where(ChatSession.course_id == course_id)
    if mode is not None:
        statement = statement.where(ChatSession.mode == mode)
    return int(db.session.scalar(statement) or 0)


def owned_messages(owner_id, session_id):
    return sa.select(ChatMessage).join(ChatSession).where(
        ChatSession.client_session_id == owner_id, ChatSession.id == session_id,
    )


def list_messages(owner_id, session_id, *, limit, offset):
    return db.session.scalars(owned_messages(owner_id, session_id).order_by(
        ChatMessage.created_at.asc(), ChatMessage.id.asc(),
    ).limit(limit).offset(offset)).all()


def count_messages(owner_id, session_id) -> int:
    statement = (
        sa.select(sa.func.count())
        .select_from(ChatMessage)
        .join(ChatSession)
        .where(
            ChatSession.client_session_id == owner_id,
            ChatSession.id == session_id,
        )
    )
    return int(db.session.scalar(statement) or 0)


def recent_messages(owner_id, session_id):
    """Newest first, bounded before materializing provider history."""
    return db.session.scalars(owned_messages(owner_id, session_id).order_by(
        ChatMessage.created_at.desc(), ChatMessage.id.desc(),
    ).limit(20)).all()


def latest_message_id(owner_id, session_id):
    return db.session.scalar(owned_messages(owner_id, session_id).with_only_columns(
        ChatMessage.id,
    ).order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc()).limit(1))


def history_sources(owner_id, session_id):
    # Check the entire source scope, not only cited chunks or the requested page:
    # later user questions can themselves reveal a revoked earlier answer.
    message_ids = owned_messages(owner_id, session_id).with_only_columns(ChatMessage.id)
    return db.session.execute(sa.select(
        Document, MessageDocument.used_purpose, DocumentAccess.access_status,
    ).select_from(MessageDocument).join(Document).outerjoin(DocumentAccess).where(
        MessageDocument.message_id.in_(message_ids),
    ).distinct()).all()


def citations(owner_id, session_id, message_ids):
    owned_ids = owned_messages(owner_id, session_id).with_only_columns(ChatMessage.id)
    return db.session.execute(sa.select(
        ChatCitation, DocumentChunk.document_id,
    ).join(DocumentChunk).where(
        ChatCitation.message_id.in_(message_ids), ChatCitation.message_id.in_(owned_ids),
    ).order_by(ChatCitation.id)).all()


def readable_documents(owner_id, course_id, ids, consent):
    return sa.select(Document).join(DocumentAccess).where(
        Document.client_session_id == owner_id, Document.course_id == course_id,
        Document.id.in_(ids), DocumentAccess.access_status == "ALLOWED", consent,
    )


def add_answer_sources(message_id, sources, citations):
    """Flush complete provenance before citations (required by DB triggers)."""
    db.session.add_all([
        MessageDocument(message_id=message_id, document_id=source.id,
                        source_revision_snapshot=source.revision, used_purpose="KNOWLEDGE_QA")
        for source in sources
    ])
    db.session.flush()
    db.session.add_all([
        ChatCitation(message_id=message_id, chunk_id=UUID(item["chunk_id"]),
                     quoted_snippet=item["quoted_snippet"],
                     document_title_snapshot=item["document_title"], location_label=item["location_label"])
        for item in citations
    ])
    db.session.flush()


def add_message(owner_id, session_id, *, role, content, answer_status=None,
                has_external_knowledge=False, external_knowledge_note=None,
                message_type="CHAT", is_partial_content=False, coverage_note=None):
    """Flush an internal message; caller validates business data and commits.

    Used by the send/summary services, never exposed as an arbitrary
    message-write endpoint. Source links/citations belong in that same transaction.
    """
    if get_session(owner_id, session_id) is None:
        raise ChatError(404, "CHAT_SESSION_NOT_FOUND", "Không tìm thấy phiên hội thoại.")
    message = ChatMessage(
        chat_session_id=session_id, role=role, content=content, answer_status=answer_status,
        has_external_knowledge=has_external_knowledge, external_knowledge_note=external_knowledge_note,
        message_type=message_type, is_partial_content=is_partial_content, coverage_note=coverage_note,
        # PostgreSQL now() is identical for a whole transaction. Assign separate
        # times so a future USER/ASSISTANT pair retains its insertion order.
        created_at=datetime.now(timezone.utc),
    )
    db.session.add(message)
    db.session.flush()
    return message
