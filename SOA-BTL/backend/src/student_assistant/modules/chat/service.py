"""Chat lifecycle, permission-aware history and transactional question submission."""

from uuid import UUID

import sqlalchemy as sa

from ...extensions import db
from ...integrations.embeddings import EmbeddingError
from ...integrations.llm import ANSWER_SCHEMA, LLMError, MAX_CONTEXT_CHARS, MAX_OUTPUT_CHARS, valid_text
from . import rag, repository, schemas
from .dependencies import question_ai, require_auth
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


def list_sessions_paginated(owner_id, filters):
    """Phiên bản V2 trả kèm tổng số bản ghi để tạo pagination envelope."""
    items = list_sessions(owner_id, filters)
    total = repository.count_sessions(
        owner_id, course_id=filters["course_id"], mode=filters["mode"],
    )
    return items, total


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


def list_messages_paginated(owner_id, session_id, page):
    """Phiên bản V2 trả kèm tổng số tin nhắn sau khi kiểm tra đầy đủ quyền lịch sử."""
    items = list_messages(owner_id, session_id, page)
    total = repository.count_messages(owner_id, session_id)
    return items, total


def question_history(messages):
    """Keep the most recent suffix within the LLM client's limits."""
    history = []
    remaining = MAX_CONTEXT_CHARS
    for message in messages:
        if not valid_text(message.content, min(MAX_OUTPUT_CHARS, remaining)):
            break
        history.append({"role": message.role.lower(), "content": message.content})
        remaining -= len(message.content)
    return list(reversed(history))


def general_answer(response):
    """Validate even injected adapters before writing or returning their output."""
    if (
        not isinstance(response, dict) or set(response) != set(ANSWER_SCHEMA["required"])
        or not valid_text(response.get("content"), MAX_OUTPUT_CHARS)
        or response["answer_status"] not in ("ANSWERED", "INSUFFICIENT_CONTEXT")
        or response["has_external_knowledge"] is not True
        or not valid_text(response["external_knowledge_note"], 2000)
        or response["citations"] != []
    ):
        raise ChatError(503, "CHAT_ANSWER_INVALID", "Dịch vụ AI trả về câu trả lời không hợp lệ.")
    return {
        "content": response["content"].strip(), "answer_status": response["answer_status"],
        "has_external_knowledge": True,
        "external_knowledge_note": response["external_knowledge_note"].strip(),
    }


def send_message(owner_id, session_id, values):
    """Persist the whole exchange only after AI success and fresh access checks."""
    try:
        return _send_message(owner_id, session_id, values)
    except (LLMError, EmbeddingError) as error:
        db.session.rollback()
        raise ChatError(error.status, error.code, str(error)) from None
    except Exception:
        db.session.rollback()
        raise


def _send_message(owner_id, session_id, values):
    session = repository.get_session(owner_id, session_id)
    if session is None:
        raise ChatError(404, "CHAT_SESSION_NOT_FOUND", "Không tìm thấy phiên hội thoại.")
    if session.mode == "MULTI_COURSE_SUMMARY":
        raise ChatError(409, "CHAT_MODE_CONFLICT", "Phiên tóm tắt nhiều môn không hỗ trợ gửi câu hỏi.")
    if session.mode == "GENERAL" and "document_ids" in values:
        raise schemas.invalid("document_ids")
    require_history_access(owner_id, session)
    if session.mode == "COURSE_CONTEXT":
        if "document_ids" not in values:
            raise ChatError(422, "CHAT_DOCUMENT_SCOPE_REQUIRED", "Cần chọn tài liệu cho câu hỏi theo môn.")

    mode, course_id = session.mode, session.course_id
    recent = repository.recent_messages(owner_id, session_id)
    version = recent[0].id if recent else None
    history = question_history(recent)
    context = None
    if mode == "COURSE_CONTEXT":
        context = rag.retrieve(owner_id, course_id, values["document_ids"], values["content"])
        # Embedding is network I/O too: source or history access may have been
        # revoked while awaiting its response. Recheck before sending to LLM.
        require_unchanged_session(owner_id, session_id, mode, course_id, version)
    # Do not keep a database transaction/connection open across network I/O.
    db.session.rollback()
    excerpts = context.excerpts() if context is not None else []
    if context is not None and not excerpts:
        response = rag.insufficient_answer()
    else:
        with question_ai() as ai:
            response = ai.answer_question(values["content"], excerpts, history=history, mode=mode)
    citations = []
    if context is None:
        answer = general_answer(response)
    else:
        answer, citations = rag.grounded_answer(response, context)

    # Serialize the final write on PostgreSQL. A competing request that used the
    # same history must retry, rather than interleave two stale exchanges.
    require_unchanged_session(owner_id, session_id, mode, course_id, version, lock=True)
    if context is not None:
        rag.check_sources(owner_id, course_id, values["document_ids"], context.sources, lock=True)
    repository.add_message(owner_id, session_id, role="USER", content=values["content"])
    message = repository.add_message(owner_id, session_id, role="ASSISTANT", **answer)
    if context is not None:
        used = {chunk["document_id"] for chunk in context.chunks.values()}
        repository.add_answer_sources(message.id, [context.sources[key] for key in sorted(used)], citations)
    result = schemas.message_response(message, citations)
    db.session.commit()
    return result


def require_unchanged_session(owner_id, session_id, mode, course_id, version, *, lock=False):
    session = repository.get_session(owner_id, session_id, lock=lock)
    if session is None:
        raise ChatError(404, "CHAT_SESSION_NOT_FOUND", "Không tìm thấy phiên hội thoại.")
    if (session.mode, session.course_id) != (mode, course_id):
        raise ChatError(409, "CHAT_SESSION_CHANGED", "Phiên hội thoại vừa thay đổi. Hãy thử lại.")
    require_history_access(owner_id, session)
    if repository.latest_message_id(owner_id, session_id) != version:
        raise ChatError(409, "CHAT_HISTORY_CHANGED", "Hội thoại có tin nhắn mới. Hãy gửi lại câu hỏi.")
