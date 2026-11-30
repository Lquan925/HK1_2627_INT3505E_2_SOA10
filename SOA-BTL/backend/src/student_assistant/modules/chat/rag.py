"""Retrieve authorized current chunks and validate grounded Chat answers."""

from dataclasses import dataclass
from math import isfinite
from uuid import UUID

import sqlalchemy as sa

from ...extensions import db
from ...integrations.embeddings import invalid_response as invalid_embedding
from ...integrations.llm import ANSWER_SCHEMA, MAX_CONTEXT_CHARS, MAX_OUTPUT_CHARS, valid_text
from ..documents import repository as document_repository, vector_repository
from ..documents.models import Document, DocumentChunk
from . import repository
from .dependencies import question_embedding, require_auth
from .errors import ChatError, access_denied, invalid_session


PURPOSE = "KNOWLEDGE_QA"
RETRIEVAL_LIMIT = 24


@dataclass(frozen=True)
class Source:
    id: UUID
    generation: UUID
    revision: str | None
    title: str


@dataclass
class Context:
    sources: dict[UUID, Source]
    chunks: dict[str, dict]

    def excerpts(self):
        return [{"chunk_id": key, "text": value["text"], "location_label": value["location_label"]}
                for key, value in self.chunks.items()]


def document_scope(owner_id, course_id, ids):
    # course_id comes from the owned ChatSession, not the request body.
    consent = require_auth().consent_clause(owner_id, course_id, PURPOSE)
    return repository.readable_documents(owner_id, course_id, ids, consent)


def require_documents(owner_id, course_id, ids, *, lock=False):
    statement = document_scope(owner_id, course_id, ids).order_by(Document.id).execution_options(
        populate_existing=True,
    )
    if lock:
        statement = statement.with_for_update(of=Document)
    documents = db.session.scalars(statement).all()
    if len(documents) != len(ids):
        raise access_denied()
    auth = require_auth()
    if auth.can_access_course(owner_id, course_id) is not True:
        raise access_denied()
    for document in documents:
        if auth.can_access_source(owner_id, course_id, document.external_doc_id) is not True:
            raise access_denied()
    if not repository.active_owner(owner_id):
        raise invalid_session()
    if any(doc.index_status != "INDEXED" or doc.active_index_generation is None for doc in documents):
        raise ChatError(422, "DOCUMENT_NOT_INDEXED", "Tài liệu chưa được lập chỉ mục.")
    return documents


def require_profile(documents, model, dimensions):
    compatible_ids = set(db.session.scalars(document_repository.active_chunks(documents).with_only_columns(
        DocumentChunk.document_id,
    ).where(
        DocumentChunk.embedding_model == model,
        sa.func.vector_dims(DocumentChunk.embedding) == dimensions,
    ).order_by(None).distinct()).all())
    if compatible_ids != {doc.id for doc in documents}:
        raise ChatError(422, "DOCUMENT_NOT_INDEXED", "Cần đồng bộ tài liệu với model và số chiều embedding hiện tại.")


def check_sources(owner_id, course_id, ids, sources, *, lock=False):
    documents = require_documents(owner_id, course_id, ids, lock=lock)
    if any((doc.active_index_generation, doc.source_revision) !=
           (sources[doc.id].generation, sources[doc.id].revision) for doc in documents):
        raise ChatError(409, "DOCUMENT_CHANGED", "Tài liệu vừa được cập nhật. Hãy gửi lại câu hỏi.")
    return documents


def retrieve(owner_id, course_id, ids, question):
    documents = require_documents(owner_id, course_id, ids)
    sources = {doc.id: Source(doc.id, doc.active_index_generation, doc.source_revision, doc.title)
               for doc in documents}
    with question_embedding() as embedding:
        model, dimensions = embedding.embedding_profile()
        if not valid_text(model, 200) or type(dimensions) is not int or not 1 <= dimensions <= 16000:
            raise invalid_embedding()
        require_profile(documents, model, dimensions)
        # Only scalar snapshots survive rollback; no DB connection during AI I/O.
        db.session.rollback()
        vectors = embedding.embed_texts([question], model, dimensions)
    if (not isinstance(vectors, list) or len(vectors) != 1 or not isinstance(vectors[0], list)
        or len(vectors[0]) != dimensions
        or not all(type(value) in (int, float) and isfinite(value) and abs(value) <= 1e18 for value in vectors[0])
        or not any(abs(value) >= 1e-18 for value in vectors[0])):
        raise invalid_embedding()

    documents = check_sources(owner_id, course_id, ids, sources)
    require_profile(documents, model, dimensions)
    ranked = vector_repository.search_chunks(
        owner_id, PURPOSE, ids, course_id, model, vectors[0], RETRIEVAL_LIMIT,
        document_scope=document_scope(owner_id, course_id, ids),
    )
    chunks = {}
    remaining = MAX_CONTEXT_CHARS
    for chunk, _title, _course, _url, _score in ranked:
        # Preserve whole excerpts and immutable source snapshots for citations.
        if chunk.index_generation != sources[chunk.document_id].generation:
            raise ChatError(409, "DOCUMENT_CHANGED", "Tài liệu vừa được cập nhật. Hãy gửi lại câu hỏi.")
        if not valid_text(chunk.content, remaining):
            continue
        chunks[str(chunk.id)] = {"document_id": chunk.document_id, "text": chunk.content,
                                 "location_label": chunk.location_label}
        remaining -= len(chunk.content)
    return Context(sources, chunks)


def insufficient_answer():
    return {"content": "Chưa có đủ tài liệu phù hợp để trả lời câu hỏi. Hãy chọn hoặc đồng bộ tài liệu môn học.",
            "answer_status": "INSUFFICIENT_CONTEXT", "has_external_knowledge": False,
            "external_knowledge_note": None, "citations": []}


def grounded_answer(response, context):
    def invalid():
        return ChatError(503, "CHAT_ANSWER_INVALID", "Câu trả lời hoặc trích dẫn AI không khớp tài liệu nguồn.")

    if (not isinstance(response, dict) or set(response) != set(ANSWER_SCHEMA["required"])
        or not valid_text(response.get("content"), MAX_OUTPUT_CHARS)
        or response["answer_status"] not in ("ANSWERED", "INSUFFICIENT_CONTEXT")
        or response["has_external_knowledge"] is not False or response["external_knowledge_note"] is not None
        or not isinstance(response["citations"], list)):
        raise invalid()
    citations = []
    items = response["citations"]
    if response["answer_status"] == "INSUFFICIENT_CONTEXT":
        if items:
            raise invalid()
    elif not 1 <= len(items) <= 10:
        raise invalid()
    seen = set()
    for item in items:
        if not isinstance(item, dict) or set(item) != {"chunk_id", "quote"}:
            raise invalid()
        key, quote = item["chunk_id"], item["quote"]
        chunk = context.chunks.get(key) if isinstance(key, str) else None
        if chunk is None or not valid_text(quote, 300) or quote not in chunk["text"]:
            raise invalid()
        if (key, quote) not in seen:
            seen.add((key, quote))
            source = context.sources[chunk["document_id"]]
            citations.append({"chunk_id": key, "document_id": str(source.id),
                              "quoted_snippet": quote, "document_title": source.title,
                              "location_label": chunk["location_label"]})
    answer = {key: value for key, value in response.items() if key != "citations"}
    answer["content"] = answer["content"].strip()
    return answer, citations
