"""Authorize, index and retrieve document content."""

import re
from collections.abc import Sequence
from math import isfinite
from uuid import uuid4

import sqlalchemy as sa

from ...extensions import db
from . import repository, vector_repository
from .dependencies import require_dependency
from .errors import DocumentError
from .extraction import unreadable
from .models import Document, DocumentChunk
from .schemas import metadata_response


CHUNK_SIZE = 1000
CHUNK_OVERLAP = 120
SEARCH_PURPOSE = "KNOWLEDGE_SEARCH"
SUMMARY_PURPOSE = "DOCUMENT_SUMMARY"

PARAGRAPH_BREAK = re.compile(r"(?P<gap>\n(?:[^\S\n]*\n)+)")
SENTENCE_BREAK = re.compile(r"""(?<=[.!?…])["'”’»）)\]]*(?P<gap>\s+)""")
WHITESPACE = re.compile(r"\s+")


def _text_spans(content, separator, start, end):
    for match in separator.finditer(content, start, end):
        yield start, match.start("gap")
        start = match.end()
    if start < end:
        yield start, end


def _split_oversized_sentence(content, start, end):
    while end - start > CHUNK_SIZE:
        limit = start + CHUNK_SIZE
        line_break = content.rfind("\n", start + CHUNK_SIZE // 2, limit + 1)
        spaces = list(WHITESPACE.finditer(content, start + 1, limit + 1))
        if line_break == -1 and not spaces:
            yield start, limit, None
            start = limit - CHUNK_OVERLAP
            continue

        cut = line_break if line_break != -1 else spaces[-1].start()
        yield start, cut, None
        # Start the overlap at a word boundary, or skip it if no word fits.
        overlap = WHITESPACE.search(content, max(start + 1, cut - CHUNK_OVERLAP), cut)
        start = overlap.end() if overlap else WHITESPACE.match(content, cut).end()
    if start < end:
        yield start, end, None


def _chunk_units(content):
    for start, end in _text_spans(content, PARAGRAPH_BREAK, 0, len(content)):
        sentences = list(_text_spans(content, SENTENCE_BREAK, start, end))
        if end - start <= CHUNK_SIZE:
            # Keep a paragraph intact and record its last sentence for overlap.
            yield start, end, sentences[-1][0]
            continue
        for first, last in sentences:
            if last - first <= CHUNK_SIZE:
                yield first, last, first
            else:
                yield from _split_oversized_sentence(content, first, last)


def _section_chunks(content):
    if len(content) <= CHUNK_SIZE:
        yield content
        return

    units = iter(_chunk_units(content))
    start, end, sentence_start = next(units)
    for unit_start, unit_end, unit_sentence_start in units:
        if unit_end - start > CHUNK_SIZE:
            yield content[start:end].strip()
            start = unit_start
            if (
                sentence_start is not None
                and end - sentence_start <= CHUNK_OVERLAP
                and unit_end - sentence_start <= CHUNK_SIZE
            ):
                start = sentence_start
        end, sentence_start = unit_end, unit_sentence_start
    yield content[start:end].strip()


def split_sections(sections):
    chunks = []
    for content, label in sections:
        content = content.replace("\r\n", "\n").replace("\r", "\n").strip()
        if content:
            chunks.extend((text, label) for text in _section_chunks(content) if text)
    if not chunks:
        raise unreadable()
    return chunks


def access_denied():
    return DocumentError(403, "DOCUMENT_ACCESS_DENIED", "Không đủ quyền sử dụng tài liệu.")


def invalid_session():
    return DocumentError(401, "INVALID_SESSION", "Phiên không hợp lệ hoặc đã hết hạn.")


def require_active_session(owner_id):
    if not require_dependency("DOCUMENT_AUTH").is_active(owner_id):
        raise invalid_session()


def require_source_access(owner_id, course_id, external_doc_id):
    if require_dependency("DOCUMENT_AUTH").can_access_source(owner_id, course_id, external_doc_id) is not True:
        raise access_denied()


def require_document_consent(owner_id, course_id, purpose):
    if not db.session.scalar(sa.select(repository.document_consent(owner_id, course_id, purpose))):
        raise access_denied()


def authorize_sync(owner_id, metadata):
    require_document_consent(owner_id, metadata.course_id, metadata.purpose)
    require_source_access(owner_id, metadata.course_id, metadata.external_doc_id)


def embedding_profile():
    model, dimensions = require_dependency("DOCUMENT_AI").embedding_profile()
    if not isinstance(model, str) or not model.strip() or type(dimensions) is not int or not 1 <= dimensions <= 16_000:
        raise DocumentError(503, "DOCUMENT_EMBEDDING_INVALID", "Cấu hình embedding không hợp lệ.")
    return model, dimensions


def embed_texts(texts, model, dimensions):
    vectors = require_dependency("DOCUMENT_AI").embed_texts(texts, model, dimensions)
    if isinstance(vectors, Sequence) and len(vectors) == len(texts) and all(
        isinstance(vector, Sequence)
        and not isinstance(vector, (str, bytes, bytearray))
        and len(vector) == dimensions
        and all(type(value) in {float, int} and abs(value) <= 1e18 and isfinite(value) for value in vector)
        and any(abs(value) >= 1e-18 for value in vector)
        for vector in vectors
    ):
        return vectors
    raise DocumentError(503, "DOCUMENT_EMBEDDING_INVALID", "Vector trả về không phù hợp với chỉ mục.")


def same_index(document, metadata, profile):
    return (
        document is not None and document.index_status == "INDEXED"
        and document.source_revision == metadata.source_revision
        and repository.chunk_profile(document) == profile
    )


def sync_document(owner_id, metadata, sections, partial):
    chunks = split_sections(sections)
    model, dimensions = embedding_profile()
    profile = [(text, label, model, dimensions) for text, label in chunks]
    existing = db.session.scalar(repository.sync_target(owner_id, metadata))
    original_generation = existing.active_index_generation if existing else None
    vectors = None
    if not same_index(existing, metadata, profile):
        # Kết thúc giao dịch đọc trước khi gọi dịch vụ embedding.
        db.session.rollback()
        vectors = embed_texts([chunk[0] for chunk in chunks], model, dimensions)
        authorize_sync(owner_id, metadata)
    document, created = repository.lock_sync_target(owner_id, metadata)
    require_active_session(owner_id)
    require_document_consent(owner_id, metadata.course_id, metadata.purpose)
    if not same_index(document, metadata, profile):
        if vectors is None or document.active_index_generation != original_generation:
            raise DocumentError(409, "DOCUMENT_SYNC_CONFLICT", "Tài liệu vừa được đồng bộ. Hãy thử lại.")
        generation = uuid4()
        db.session.add_all([
            DocumentChunk(
                document_id=document.id, index_generation=generation, source_revision=metadata.source_revision,
                chunk_index=index, content=text, location_label=label, embedding=vector, embedding_model=model,
            )
            for index, ((text, label), vector) in enumerate(zip(chunks, vectors, strict=True))
        ])
        # Ghi chunk mới và chuyển chỉ mục trong cùng giao dịch.
        document.active_index_generation = generation
        document.index_status = "INDEXED"
    document.title = metadata.title
    document.source_url = metadata.source_url
    document.source_revision = metadata.source_revision
    document.is_partial_content = partial
    repository.mark_source_checked(document.id)
    result = metadata_response(document)
    db.session.commit()
    return result, 201 if created else 200


def scoped_documents(owner_id, purpose, ids, course_id, *, verify_source=True, lock=False):
    statement = repository.readable_documents(owner_id, purpose, ids, course_id).execution_options(
        populate_existing=True,
    )
    if lock:
        statement = statement.order_by(Document.id).with_for_update(of=Document)
    documents = db.session.scalars(statement).all()
    if len(documents) != len(ids):
        raise access_denied()
    if verify_source:
        for document in documents:
            require_source_access(owner_id, document.course_id, document.external_doc_id)
        require_active_session(owner_id)
    return documents


def require_index(documents):
    if any(doc.index_status != "INDEXED" or not doc.active_index_generation for doc in documents):
        raise DocumentError(422, "DOCUMENT_NOT_INDEXED", "Tài liệu chưa được lập chỉ mục.")


def ranked_chunks(owner_id, purpose, ids, course_id, query, limit, documents):
    require_index(documents)
    model, dimensions = embedding_profile()
    vector = embed_texts([query], model, dimensions)[0]
    documents = scoped_documents(owner_id, purpose, ids, course_id)
    require_index(documents)
    dimensions_match = db.session.scalars(repository.active_chunks(documents).with_only_columns(
        DocumentChunk.document_id,
    ).where(
        DocumentChunk.embedding_model == model,
        sa.func.vector_dims(DocumentChunk.embedding) == dimensions,
    ).order_by(None).distinct()).all()
    if len(dimensions_match) != len(ids):
        raise DocumentError(422, "DOCUMENT_NOT_INDEXED", "Tài liệu cần đồng bộ lại với model embedding hiện tại.")
    results = vector_repository.search_chunks(owner_id, purpose, ids, course_id, model, vector, limit, query)
    return results, documents


def search_documents(owner_id, ids, course_id, query, limit):
    documents = scoped_documents(owner_id, SEARCH_PURPOSE, ids, course_id)
    results, _ = ranked_chunks(owner_id, SEARCH_PURPOSE, ids, course_id, query, limit, documents)
    return [
        {
            "chunk_id": str(chunk.id),
            "document_id": str(chunk.document_id),
            "document_title": title,
            "course_id": course,
            "snippet": chunk.content[:300],
            "location_label": chunk.location_label,
            "relevance_score": min(score, 1.0),
            "source_url": url,
        }
        for chunk, title, course, url, score in results
    ]


def get_chunk(owner_id, document_id, chunk_id):
    candidate = db.session.execute(sa.select(DocumentChunk, Document).join(
        Document, Document.id == DocumentChunk.document_id,
    ).where(
        Document.client_session_id == owner_id, Document.id == document_id, DocumentChunk.id == chunk_id,
    )).one_or_none()
    if candidate is None:
        raise DocumentError(404, "CHUNK_NOT_FOUND", "Không tìm thấy đoạn tài liệu.")
    chunk, document = candidate
    active = chunk.index_generation == document.active_index_generation
    search_allowed = active and db.session.scalar(repository.readable_documents(
        owner_id, SEARCH_PURPOSE, [document_id],
    ).with_only_columns(Document.id)) is not None
    title = document.title
    if not search_allowed:
        if db.session.scalar(repository.readable_documents(
            owner_id, SUMMARY_PURPOSE, [document_id],
        ).with_only_columns(Document.id)) is None:
            raise access_denied()
        citation_title = require_dependency("DOCUMENT_CHAT").summary_citation_title(owner_id, document_id, chunk_id)
        if citation_title is None:
            raise DocumentError(404, "CHUNK_NOT_FOUND", "Không tìm thấy đoạn tài liệu.")
        title = citation_title
    require_source_access(owner_id, document.course_id, document.external_doc_id)
    require_active_session(owner_id)
    return {
        "document_id": str(document_id),
        "chunk_id": str(chunk_id),
        "content": chunk.content,
        "document_title": title,
        "location_label": chunk.location_label,
        "source_url": document.source_url if active else None,
    }
