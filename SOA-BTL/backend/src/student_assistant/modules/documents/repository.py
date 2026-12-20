"""Persist document metadata and select authorized document scopes."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from ...extensions import db
from .dependencies import require_dependency
from .models import Document, DocumentAccess, DocumentChunk


def owned_documents(owner_id):
    return sa.select(Document).where(Document.client_session_id == owner_id)


def document_consent(owner_id, course_id, purpose=None):
    return require_dependency("DOCUMENT_AUTH").consent_clause(owner_id, course_id, purpose)


def readable_documents(owner_id, purpose, document_ids, course_id=None):
    statement = owned_documents(owner_id).join(DocumentAccess).where(
        Document.id.in_(document_ids),
        DocumentAccess.access_status == "ALLOWED",
        document_consent(owner_id, Document.course_id, purpose),
    )
    if course_id is not None:
        statement = statement.where(Document.course_id == course_id)
    return statement


def list_documents(owner_id, course_id, limit, offset):
    statement = owned_documents(owner_id).where(document_consent(owner_id, Document.course_id))
    if course_id is not None:
        statement = statement.where(Document.course_id == course_id)
    return db.session.scalars(statement.order_by(
        Document.created_at.desc(), Document.id,
    ).limit(limit).offset(offset)).all()


def count_documents(owner_id, course_id) -> int:
    statement = (
        sa.select(sa.func.count())
        .select_from(Document)
        .where(
            Document.client_session_id == owner_id,
            document_consent(owner_id, Document.course_id),
        )
    )
    if course_id is not None:
        statement = statement.where(Document.course_id == course_id)
    return int(db.session.scalar(statement) or 0)


def sync_target(owner_id, metadata):
    return owned_documents(owner_id).where(
        Document.course_id == metadata.course_id,
        Document.external_doc_id == metadata.external_doc_id,
    )


def lock_sync_target(owner_id, metadata):
    # Hai lượt đồng bộ cùng tài liệu dùng chung một bản ghi.
    inserted_id = db.session.scalar(insert(Document).values(
        client_session_id=owner_id,
        course_id=metadata.course_id,
        external_doc_id=metadata.external_doc_id,
        title=metadata.title,
    ).on_conflict_do_nothing(
        constraint="uq_documents_owner_course_external",
    ).returning(Document.id))
    document = db.session.scalar(sync_target(owner_id, metadata).with_for_update().execution_options(
        populate_existing=True,
    ))
    return document, inserted_id is not None


def mark_source_checked(document_id):
    values = {
        "access_status": "ALLOWED",
        "last_checked_at": sa.func.clock_timestamp(),
        "permission_source": "PORTAL_VERIFIER",
    }
    db.session.execute(insert(DocumentAccess).values(document_id=document_id, **values).on_conflict_do_update(
        index_elements=[DocumentAccess.document_id], set_=values,
    ))


def active_chunks(documents):
    keys = [(doc.id, doc.active_index_generation) for doc in documents if doc.active_index_generation]
    return sa.select(DocumentChunk).where(
        sa.tuple_(DocumentChunk.document_id, DocumentChunk.index_generation).in_(keys),
    ).order_by(DocumentChunk.document_id, DocumentChunk.chunk_index)


def chunk_profile(document):
    return db.session.execute(active_chunks([document]).with_only_columns(
        DocumentChunk.content, DocumentChunk.location_label, DocumentChunk.embedding_model,
        sa.func.vector_dims(DocumentChunk.embedding),
    )).all()
