"""Blueprint mục tiêu điểm và dự tính điểm cần đạt (UC08, UC09)."""

from flask import Blueprint, jsonify, request

from ...shared.auth import current_owner_id, require_session
from ...shared.validation import json_object
from . import schemas, service

bp = Blueprint("grade_planning", __name__)


@bp.get("/grade-goals")
@require_session
def list_grade_goals():
    """Lấy danh sách mục tiêu điểm số đã thiết lập của phiên hiện tại."""
    course_id, limit, offset = schemas.parse_list_query(request.args)
    goals = service.list_goals(current_owner_id(), course_id, limit, offset)
    return jsonify([schemas.serialize_grade_goal(goal) for goal in goals]), 200


@bp.post("/grade-goals")
@require_session
def create_grade_goal():
    """Thiết lập mục tiêu điểm số cho môn học hoặc nhóm bài quiz (UC08)."""
    payload = schemas.parse_create_grade_goal(json_object(max_bytes=32 * 1024))
    goal = service.create_goal(current_owner_id(), payload)
    return jsonify(schemas.serialize_grade_goal(goal)), 201


@bp.patch("/grade-goals/<goal_id>")
@require_session
def update_grade_goal(goal_id: str):
    """Cập nhật mức điểm mục tiêu đã thiết lập (UC08 - Luồng A1)."""
    parsed_id = schemas.parse_uuid(goal_id)
    target_score = schemas.parse_update_grade_goal(json_object(max_bytes=16 * 1024))
    goal = service.update_goal(current_owner_id(), parsed_id, target_score)
    return jsonify(schemas.serialize_grade_goal(goal)), 200


@bp.post("/grade-goals/<goal_id>/calculate")
@require_session
def calculate_grade(goal_id: str):
    """Dự tính mức điểm cần đạt ở các bài quiz còn lại (UC09 - Stateless)."""
    parsed_id = schemas.parse_uuid(goal_id)
    components = schemas.parse_calculate_grade(json_object(max_bytes=128 * 1024))
    result = service.calculate_grade(current_owner_id(), parsed_id, components)
    return jsonify(result), 200
