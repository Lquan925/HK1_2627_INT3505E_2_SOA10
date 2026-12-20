"""Các endpoint API phiên bản V2 (breaking changes chuẩn hóa pagination & Bearer-only).

So với ``/api/v1``:
1. Chuẩn hóa cấu trúc phản hồi danh sách thành pagination envelope:
   ``{"items": [...], "pagination": {"limit", "offset", "total", "has_more"}}``.
2. Loại bỏ hoàn toàn legacy header ``X-Session-Token``; chỉ chấp nhận
   ``Authorization: Bearer <JWT>``.
"""

from flask import Blueprint, g, jsonify, request

from ..errors import ApiError
from ..extensions import db
from ..modules.chat import schemas as chat_schemas
from ..modules.chat import service as chat_service
from ..modules.chat.errors import ChatError
from ..modules.documents import repository as documents_repository
from ..modules.documents import schemas as documents_schemas
from ..modules.documents import service as documents_service
from ..modules.documents.dependencies import require_dependency as require_document_dependency
from ..modules.documents.errors import DocumentError
from ..shared.auth import read_bearer_token

documents_v2_bp = Blueprint("documents_v2", __name__)
chat_v2_bp = Blueprint("chat_v2", __name__)


def build_pagination(limit: int, offset: int, total: int, item_count: int) -> dict:
    """Chuẩn hóa siêu dữ liệu phân trang dùng chung cho mọi list API ở V2."""
    return {
        "limit": limit,
        "offset": offset,
        "total": total,
        "has_more": (offset + item_count) < total,
    }


@documents_v2_bp.before_request
def authenticate_documents_v2():
    owner = require_document_dependency("DOCUMENT_AUTH").authenticate(read_bearer_token())
    if owner is None:
        raise documents_service.invalid_session()
    g.client_session_id = owner


@documents_v2_bp.errorhandler(DocumentError)
def handle_documents_v2_error(error):
    db.session.rollback()
    return jsonify(error_code=error.code, message=str(error)), error.status


@documents_v2_bp.errorhandler(ApiError)
def handle_documents_v2_api_error(error):
    db.session.rollback()
    return error.to_response()


@documents_v2_bp.get("")
def list_documents_v2():
    """Danh sách tài liệu theo pagination envelope chuẩn V2."""
    course_id = documents_schemas.optional_text(request.args, "course_id")
    limit = documents_schemas.integer_arg(request.args, "limit", 50, 1, 100)
    offset = documents_schemas.integer_arg(request.args, "offset", 0, 0, 2_147_483_647)
    documents = documents_repository.list_documents(
        g.client_session_id, course_id, limit, offset
    )
    total = documents_repository.count_documents(g.client_session_id, course_id)
    items = [documents_schemas.metadata_response(doc) for doc in documents]
    return jsonify(
        {
            "items": items,
            "pagination": build_pagination(limit, offset, total, len(items)),
        }
    )


@chat_v2_bp.before_request
def authenticate_chat_v2():
    g.client_session_id = chat_service.authenticate(read_bearer_token())


@chat_v2_bp.errorhandler(ChatError)
def handle_chat_v2_error(error):
    db.session.rollback()
    return jsonify(error_code=error.code, message=str(error)), error.status


@chat_v2_bp.errorhandler(ApiError)
def handle_chat_v2_api_error(error):
    db.session.rollback()
    return error.to_response()


@chat_v2_bp.get("/sessions")
def list_chat_sessions_v2():
    """Danh sách phiên hội thoại theo pagination envelope chuẩn V2."""
    filters = chat_schemas.pagination(request.args, filters=True)
    items, total = chat_service.list_sessions_paginated(g.client_session_id, filters)
    return jsonify(
        {
            "items": items,
            "pagination": build_pagination(
                filters["limit"], filters["offset"], total, len(items)
            ),
        }
    )


@chat_v2_bp.get("/sessions/<session_id>/messages")
def list_chat_messages_v2(session_id):
    """Lịch sử tin nhắn phiên hội thoại theo pagination envelope chuẩn V2."""
    page = chat_schemas.pagination(request.args)
    items, total = chat_service.list_messages_paginated(
        g.client_session_id, chat_schemas.session_id(session_id), page
    )
    return jsonify(
        {
            "items": items,
            "pagination": build_pagination(
                page["limit"], page["offset"], total, len(items)
            ),
        }
    )
