"""Connect Documents summarization and summary chunk lookups to Chat storage."""

from uuid import UUID

import sqlalchemy as sa

from ...extensions import db
from ..documents.errors import DocumentError
from ..documents.models import DocumentChunk
from . import repository, service
from .errors import ChatError
from .models import ChatCitation, ChatMessage, ChatSession, MessageDocument


class DocumentChatAdapter:
    """Implement the DocumentChat protocol against Chat's SQLAlchemy models."""

    def validate_summary_session(
        self, owner_id: UUID, session_id: UUID, mode: str, course_id: str | None,
    ) -> None:
        session = repository.get_session(owner_id, session_id)
        if session is None:
            raise DocumentError(404, "CHAT_SESSION_NOT_FOUND", "Không tìm thấy phiên hội thoại.")
        if (session.mode, session.course_id) != (mode, course_id):
            raise DocumentError(
                409,
                "CHAT_MODE_CONFLICT",
                "Phiên hội thoại không phù hợp với phạm vi môn học của bản tóm tắt.",
            )
        try:
            service.require_history_access(owner_id, session)
        except ChatError as error:
            raise DocumentError(error.status, error.code, str(error)) from None

    def save_summary(
        self,
        *,
        owner_id: UUID,
        session_id: UUID | None,
        mode: str,
        course_id: str | None,
        summary: str,
        is_partial_content: bool,
        coverage_note: str,
        source_revisions: dict[UUID, str | None],
        citations: list[dict],
    ) -> tuple[UUID, UUID]:
        if session_id is None:
            session = repository.create_session(
                owner_id, mode=mode, course_id=course_id, course_name=None,
            )
        else:
            session = repository.get_session(owner_id, session_id, lock=True)
            if session is None:
                raise DocumentError(404, "CHAT_SESSION_NOT_FOUND", "Không tìm thấy phiên hội thoại.")
            if (session.mode, session.course_id) != (mode, course_id):
                raise DocumentError(
                    409,
                    "CHAT_MODE_CONFLICT",
                    "Phiên hội thoại không phù hợp với phạm vi môn học của bản tóm tắt.",
                )

        message = repository.add_message(
            owner_id,
            session.id,
            role="ASSISTANT",
            message_type="SUMMARY",
            content=summary,
            answer_status="ANSWERED",
            has_external_knowledge=False,
            external_knowledge_note=None,
            is_partial_content=is_partial_content,
            coverage_note=coverage_note,
        )
        db.session.add_all([
            MessageDocument(
                message_id=message.id,
                document_id=document_id,
                source_revision_snapshot=revision,
                used_purpose="DOCUMENT_SUMMARY",
            )
            for document_id, revision in source_revisions.items()
        ])
        db.session.flush()
        db.session.add_all([
            ChatCitation(
                message_id=message.id,
                chunk_id=UUID(item["chunk_id"]),
                quoted_snippet=item["quoted_snippet"],
                document_title_snapshot=item["document_title"],
                location_label=item["location_label"],
            )
            for item in citations
        ])
        db.session.flush()
        return session.id, message.id

    def summary_citation_title(self, owner_id: UUID, document_id: UUID, chunk_id: UUID) -> str | None:
        statement = (
            sa.select(ChatCitation.document_title_snapshot)
            .join(ChatMessage, ChatMessage.id == ChatCitation.message_id)
            .join(ChatSession, ChatSession.id == ChatMessage.chat_session_id)
            .join(DocumentChunk, DocumentChunk.id == ChatCitation.chunk_id)
            .join(
                MessageDocument,
                sa.and_(
                    MessageDocument.message_id == ChatMessage.id,
                    MessageDocument.document_id == document_id,
                    MessageDocument.used_purpose == "DOCUMENT_SUMMARY",
                ),
            )
            .where(
                ChatSession.client_session_id == owner_id,
                ChatMessage.message_type == "SUMMARY",
                ChatCitation.chunk_id == chunk_id,
                DocumentChunk.document_id == document_id,
            )
            .order_by(ChatCitation.id.asc())
            .limit(1)
        )
        return db.session.scalar(statement)
