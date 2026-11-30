"""pgvector search over current chunks in an authorized document scope."""

import sqlalchemy as sa

from ...extensions import db
from .models import Document, DocumentChunk
from .repository import readable_documents


def search_chunks(owner_id, purpose, document_ids, course_id, model, embedding, limit, query=None,
                  *, document_scope=None):
    # Chat supplies a trusted server-built scope using CHAT_AUTH. Documents
    # keeps its existing DOCUMENT_AUTH scope; neither accepts SQL from clients.
    if document_scope is None:
        document_scope = readable_documents(owner_id, purpose, document_ids, course_id)
    scope = document_scope.where(
        Document.index_status == "INDEXED",
    ).subquery()
    compatible = sa.and_(
        DocumentChunk.embedding_model == model,
        sa.func.vector_dims(DocumentChunk.embedding) == len(embedding),
    )
    # CASE bảo đảm chỉ tính khoảng cách cho vector cùng model và số chiều.
    distance = sa.case((compatible, DocumentChunk.embedding.cosine_distance(embedding)))
    score = sa.cast(1 - distance, sa.Float)
    if query is not None:
        keyword_hit = sa.func.strpos(sa.func.lower(DocumentChunk.content), sa.func.lower(query)) > 0
        score = sa.case((keyword_hit, 1.0), else_=score)
    score = score.label("relevance_score")
    return db.session.execute(sa.select(
        DocumentChunk, scope.c.title, scope.c.course_id, scope.c.source_url, score,
    ).join(scope, sa.and_(
        DocumentChunk.document_id == scope.c.id,
        DocumentChunk.index_generation == scope.c.active_index_generation,
    )).where(
        compatible, score > 0,
    ).order_by(
        score.desc(), distance.asc(), scope.c.course_id, scope.c.id, DocumentChunk.chunk_index,
    ).limit(limit)).all()
