"""Blueprint gợi ý cải thiện học tập và phân tích điểm yếu (UC10)."""

from flask import Blueprint, jsonify, request

from ...shared.auth import current_owner_id, require_session
from ...shared.validation import json_object
from . import schemas, service

bp = Blueprint("recommendations", __name__)


@bp.get("")
@require_session
def list_learning_analyses():
    """Liệt kê các lượt phân tích học tập còn quyền của phiên hiện tại."""
    course_id, limit, offset = schemas.parse_list_query(request.args)
    items = service.list_analyses(current_owner_id(), course_id, limit, offset)
    return jsonify([
        schemas.serialize_analysis(analysis, rows, redacted_doc_ids=redacted)
        for analysis, rows, redacted in items
    ]), 200


@bp.post("")
@require_session
def create_learning_analysis():
    """Phân tích kết quả học tập và đề xuất chủ đề ưu tiên ôn tập (UC10)."""
    payload = schemas.parse_create_analysis(json_object(max_bytes=512 * 1024))
    analysis, rows = service.create_analysis(current_owner_id(), payload)
    return jsonify(schemas.serialize_analysis(analysis, rows)), 201


@bp.get("/<analysis_id>")
@require_session
def get_learning_analysis(analysis_id: str):
    """Xem lại kết quả phân tích và gợi ý học tập đã tạo."""
    parsed_id = schemas.parse_uuid(analysis_id)
    analysis, rows, redacted = service.get_analysis(current_owner_id(), parsed_id)
    return jsonify(schemas.serialize_analysis(analysis, rows, redacted_doc_ids=redacted)), 200
