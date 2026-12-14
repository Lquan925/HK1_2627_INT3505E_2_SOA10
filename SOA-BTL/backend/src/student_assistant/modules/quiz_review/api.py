"""Blueprint đánh giá tham khảo quiz đã chấm (UC06) và gợi ý comment (UC07)."""

from flask import Blueprint, jsonify, request

from ...shared.auth import current_owner_id, require_session
from ...shared.validation import json_object
from ..comments import schemas as comment_schemas, service as comment_service
from . import schemas, service

bp = Blueprint("quiz_reviews", __name__)


@bp.get("")
@require_session
def list_quiz_reviews():
    """Liệt kê các lượt đánh giá quiz của phiên hiện tại còn consent."""
    course_id, limit, offset = schemas.parse_list_query(request.args)
    rows = service.list_reviews(current_owner_id(), course_id, limit, offset)
    return jsonify([schemas.serialize_quiz_review(review, items) for review, items in rows]), 200


@bp.post("")
@require_session
def create_quiz_review():
    """Yêu cầu AI đánh giá tham khảo bài Quiz đã chấm (UC06)."""
    payload = schemas.parse_create_quiz_review(json_object(max_bytes=512 * 1024))
    review, items = service.create_review(current_owner_id(), payload)
    return jsonify(schemas.serialize_quiz_review(review, items)), 201


@bp.get("/<review_id>")
@require_session
def get_quiz_review(review_id: str):
    """Xem lại chi tiết một lượt AI đánh giá Quiz đã lưu."""
    parsed_id = schemas.parse_uuid(review_id)
    review, items = service.get_review(current_owner_id(), parsed_id)
    return jsonify(schemas.serialize_quiz_review(review, items)), 200


@bp.post("/<review_id>/comment-suggestions")
@require_session
def create_comment_suggestion(review_id: str):
    """Tạo gợi ý nội dung Comment lịch sự để sinh viên tự gửi giảng viên (UC07 - Stateless)."""
    parsed_id = schemas.parse_uuid(review_id)
    payload = comment_schemas.parse_comment_suggestion(json_object(max_bytes=64 * 1024))
    result = comment_service.suggest_comment(current_owner_id(), parsed_id, payload)
    return jsonify(result), 200
