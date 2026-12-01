"""Summarize authorized chunks and save provenance in the Chat data model."""

import sqlalchemy as sa

from ...extensions import db
from . import repository
from .dependencies import require_dependency
from .errors import DocumentError
from .extraction import unreadable
from .service import SUMMARY_PURPOSE, ranked_chunks, scoped_documents


MAX_CONTEXT_CHARS = 24_000


def invalid_response():
    return DocumentError(503, "DOCUMENT_SUMMARY_INVALID", "Tóm tắt hoặc trích dẫn không khớp nội dung nguồn.")


def build_citations(response, chunks, documents):
    if not isinstance(response, dict):
        raise invalid_response()
    summary = response.get("summary")
    items = response.get("citations")
    if (
        not isinstance(summary, str) or not summary.strip() or len(summary) > 12_000
        or "\x00" in summary or not isinstance(items, list) or not 1 <= len(items) <= 10
    ):
        raise invalid_response()
    try:
        summary.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise invalid_response() from exc
    chunks_by_id = {str(chunk.id): chunk for chunk in chunks}
    citations = []
    seen = set()
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("chunk_id"), str):
            raise invalid_response()
        chunk = chunks_by_id.get(item["chunk_id"])
        quote = item.get("quote")
        # Trích dẫn phải khớp nguyên văn với chunk đã gửi cho AI.
        if (
            chunk is None or not isinstance(quote, str) or not quote.strip()
            or len(quote) > 300 or quote not in chunk.content
        ):
            raise invalid_response()
        if (chunk.id, quote) in seen:
            continue
        seen.add((chunk.id, quote))
        citations.append({
            "document_id": str(chunk.document_id),
            "chunk_id": str(chunk.id),
            "document_title": documents[chunk.document_id].title,
            "quoted_snippet": quote,
            "location_label": chunk.location_label,
        })
    return summary.strip(), citations


def select_context(chunks):
    parts = []
    remaining = MAX_CONTEXT_CHARS
    for chunk in chunks:
        if len(chunk.content) > remaining:
            break
        parts.append(chunk)
        remaining -= len(chunk.content)
    if not parts:
        raise unreadable()
    return parts


def summarize_documents(owner_id, ids, course_id, topic, detail_level, session_id):
    documents = scoped_documents(owner_id, SUMMARY_PURPOSE, ids, course_id)
    if any(doc.index_status != "INDEXED" or not doc.active_index_generation for doc in documents):
        raise unreadable()
    courses = {doc.course_id for doc in documents}
    session_course = next(iter(courses)) if len(courses) == 1 else None
    mode = "COURSE_CONTEXT" if session_course is not None else "MULTI_COURSE_SUMMARY"
    chat = require_dependency("DOCUMENT_CHAT")
    if session_id is not None:
        chat.validate_summary_session(owner_id, session_id, mode, session_course)

    if topic is None:
        chunks = db.session.scalars(repository.active_chunks(documents)).all()
        total_chunks = len(chunks)
    else:
        ranked, documents = ranked_chunks(owner_id, SUMMARY_PURPOSE, ids, course_id, topic, 24, documents)
        chunks = [row[0] for row in ranked]
        total_chunks = db.session.scalar(
            repository.active_chunks(documents).with_only_columns(sa.func.count()).order_by(None)
        )
    indexed = {doc.id: doc for doc in documents}
    context = select_context(chunks)
    generations = {doc.id: doc.active_index_generation for doc in documents}
    if any(chunk.index_generation != generations[chunk.document_id] for chunk in context):
        raise DocumentError(409, "DOCUMENT_CHANGED", "Tài liệu vừa đổi. Hãy thử lại.")
    used = list(dict.fromkeys(chunk.document_id for chunk in context))
    partial = len(context) < total_chunks or len(used) < len(ids) or any(
        doc.is_partial_content for doc in documents
    )
    note = (
        f"Tóm tắt theo chủ đề từ {len(context)} đoạn thuộc {len(used)}/{len(ids)} tài liệu."
        if topic else f"Tóm tắt {len(context)} đoạn văn bản đã lưu của tài liệu."
    )
    if partial:
        note += " Một phần nội dung nguồn hoặc phạm vi yêu cầu chưa được bao phủ."

    excerpts = [
        {"chunk_id": str(chunk.id), "text": chunk.content, "location_label": chunk.location_label}
        for chunk in context
    ]
    response = require_dependency("DOCUMENT_AI").summarize_excerpts(excerpts, detail_level, topic)
    summary, citations = build_citations(response, context, indexed)
    # Kiểm tra lại quyền nguồn và consent trước khi lưu tóm tắt.
    scoped_documents(owner_id, SUMMARY_PURPOSE, ids, course_id)
    current = scoped_documents(owner_id, SUMMARY_PURPOSE, ids, course_id, verify_source=False, lock=True)
    if any(doc.active_index_generation != generations[doc.id] for doc in current):
        raise DocumentError(409, "DOCUMENT_CHANGED", "Tài liệu vừa đổi. Hãy thử lại.")
    chat_session_id, message_id = chat.save_summary(
        owner_id=owner_id, session_id=session_id, mode=mode, course_id=session_course,
        summary=summary, is_partial_content=partial, coverage_note=note,
        source_revisions={doc_id: indexed[doc_id].source_revision for doc_id in used}, citations=citations,
    )
    result = {
        "summary": summary,
        "is_partial_content": partial,
        "sources": list(dict.fromkeys(indexed[doc_id].title for doc_id in used)),
        "session_id": str(chat_session_id),
        "message_id": str(message_id),
        "coverage_note": note,
        "citations": citations,
    }
    db.session.commit()
    return result
