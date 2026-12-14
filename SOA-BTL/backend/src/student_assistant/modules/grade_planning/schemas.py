"""Kiểm tra và tuần tự hóa dữ liệu cho module grade_planning (UC08, UC09)."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import math
from uuid import UUID

from ...errors import bad_request, unprocessable
from ...shared.validation import require_bool, require_enum, require_string, required
from .models import GradeGoal

SCOPE_TYPES = ("QUIZ_AVERAGE", "COURSE_FINAL")
DATA_SOURCES = ("PORTAL", "MANUAL")
SUPPORTED_GRADING_RULE = "WEIGHTED_AVERAGE"


@dataclass(frozen=True)
class CreateGradeGoalInput:
    course_id: str
    scope_type: str
    quiz_group_id: str | None
    target_score: Decimal
    max_scale: Decimal
    grading_rule: str
    data_source: str


@dataclass(frozen=True)
class GradeComponentInput:
    name: str
    weight_percent: Decimal
    max_score: Decimal
    earned_score: Decimal | None
    is_completed: bool
    data_source: str


def _parse_number(value, field: str) -> Decimal:
    """Chuyển số JSON (không nhận bool, NaN, Inf) sang Decimal chính xác."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise bad_request(f"Trường '{field}' phải là số.", {"invalid_fields": [field]})
    if isinstance(value, float) and not math.isfinite(value):
        raise bad_request(f"Trường '{field}' phải là số hữu hạn.", {"invalid_fields": [field]})
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise bad_request(f"Trường '{field}' không hợp lệ.", {"invalid_fields": [field]}) from exc
    if not parsed.is_finite():
        raise bad_request(f"Trường '{field}' phải là số hữu hạn.", {"invalid_fields": [field]})
    return parsed


def parse_uuid(raw_id: str, field: str = "goal_id") -> UUID:
    """Kiểm tra và chuyển chuỗi UUID; sai định dạng trả 400."""
    try:
        return UUID(str(raw_id))
    except (ValueError, TypeError) as exc:
        raise bad_request(f"Tham số '{field}' phải là UUID hợp lệ.", {"invalid_fields": [field]}) from exc


def parse_list_query(args) -> tuple[str | None, int, int]:
    """Đọc và kiểm tra query params course_id, limit, offset cho GET /grade-goals."""
    course_id_raw = args.get("course_id")
    course_id: str | None = None
    if course_id_raw is not None:
        if "\x00" in course_id_raw:
            raise bad_request("Tham số 'course_id' chứa ký tự không hợp lệ.", {"invalid_fields": ["course_id"]})
        course_id = course_id_raw.strip()
        if not course_id or len(course_id) > 255:
            raise bad_request("Tham số 'course_id' phải dài từ 1 đến 255 ký tự.", {"invalid_fields": ["course_id"]})

    limit = _parse_int_arg(args.get("limit"), "limit", default=50, minimum=1, maximum=100)
    offset = _parse_int_arg(args.get("offset"), "offset", default=0, minimum=0, maximum=2_147_483_647)
    return course_id, limit, offset


def _parse_int_arg(raw: str | None, field: str, default: int, minimum: int, maximum: int) -> int:
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise bad_request(f"Tham số '{field}' phải là số nguyên.", {"invalid_fields": [field]}) from exc
    if value < minimum or value > maximum:
        raise bad_request(
            f"Tham số '{field}' phải nằm trong [{minimum}, {maximum}].",
            {"invalid_fields": [field]},
        )
    return value


def parse_create_grade_goal(body: dict) -> CreateGradeGoalInput:
    """Kiểm tra cú pháp (400) và quy tắc nghiệp vụ cơ bản (422) cho CreateGradeGoalRequest."""
    course_id = require_string(body, "course_id", min_length=1, max_length=255).strip()
    if not course_id:
        raise bad_request("Trường 'course_id' không được chỉ chứa khoảng trắng.", {"invalid_fields": ["course_id"]})

    scope_type = require_enum(body, "scope_type", SCOPE_TYPES)
    target_score = _parse_number(required(body, "target_score"), "target_score")
    max_scale = _parse_number(required(body, "max_scale"), "max_scale")
    grading_rule = require_string(body, "grading_rule", min_length=1, max_length=100)
    data_source = require_enum(body, "data_source", DATA_SOURCES)

    quiz_group_raw = body.get("quiz_group_id")
    if quiz_group_raw is not None and not isinstance(quiz_group_raw, str):
        raise bad_request("Trường 'quiz_group_id' phải là chuỗi hoặc null.", {"invalid_fields": ["quiz_group_id"]})
    if isinstance(quiz_group_raw, str) and ("\x00" in quiz_group_raw or len(quiz_group_raw.strip()) > 255):
        raise bad_request("Trường 'quiz_group_id' không hợp lệ hoặc vượt quá 255 ký tự.", {"invalid_fields": ["quiz_group_id"]})
    quiz_group_id = quiz_group_raw.strip() if isinstance(quiz_group_raw, str) else None

    if grading_rule != SUPPORTED_GRADING_RULE:
        raise unprocessable(
            "UNSUPPORTED_GRADING_RULE",
            f"Hiện chỉ hỗ trợ công thức '{SUPPORTED_GRADING_RULE}'.",
            {"invalid_fields": ["grading_rule"]},
        )

    if scope_type == "QUIZ_AVERAGE":
        if not quiz_group_id:
            raise unprocessable(
                "INVALID_GRADE_SCOPE",
                "Phạm vi QUIZ_AVERAGE yêu cầu 'quiz_group_id' hợp lệ.",
                {"invalid_fields": ["quiz_group_id"]},
            )
    elif quiz_group_raw is not None:
        raise unprocessable(
            "INVALID_GRADE_SCOPE",
            "Phạm vi COURSE_FINAL không sử dụng 'quiz_group_id'.",
            {"invalid_fields": ["quiz_group_id"]},
        )

    if max_scale < Decimal("1"):
        raise unprocessable(
            "INVALID_GRADE_SCORE",
            "Thang điểm 'max_scale' phải lớn hơn hoặc bằng 1.",
            {"invalid_fields": ["max_scale"]},
        )

    if target_score < Decimal("0") or target_score > max_scale:
        raise unprocessable(
            "INVALID_GRADE_SCORE",
            "Điểm mục tiêu 'target_score' phải nằm trong khoảng [0, max_scale].",
            {"invalid_fields": ["target_score"]},
        )

    return CreateGradeGoalInput(
        course_id=course_id,
        scope_type=scope_type,
        quiz_group_id=quiz_group_id if scope_type == "QUIZ_AVERAGE" else None,
        target_score=target_score,
        max_scale=max_scale,
        grading_rule=grading_rule,
        data_source=data_source,
    )


def parse_update_grade_goal(body: dict) -> Decimal:
    """Kiểm tra payload cập nhật mục tiêu điểm (400)."""
    return _parse_number(required(body, "target_score"), "target_score")


def parse_calculate_grade(body: dict) -> list[GradeComponentInput]:
    """Kiểm tra cú pháp mảng components (400); lỗi nghiệp vụ để service xử lý (422)."""
    components_raw = required(body, "components")
    if not isinstance(components_raw, list) or not 1 <= len(components_raw) <= 200:
        raise bad_request(
            "Trường 'components' phải là mảng từ 1 đến 200 thành phần.",
            {"invalid_fields": ["components"]},
        )

    parsed: list[GradeComponentInput] = []
    for idx, item in enumerate(components_raw):
        if not isinstance(item, dict):
            raise bad_request(
                f"Phần tử components[{idx}] phải là JSON object.",
                {"invalid_fields": [f"components[{idx}]"]},
            )
        name = require_string(item, "name", min_length=1, max_length=255).strip()
        if not name:
            raise bad_request(
                f"Trường 'components[{idx}].name' không được rỗng.",
                {"invalid_fields": [f"components[{idx}].name"]},
            )
        weight_percent = _parse_number(required(item, "weight_percent"), f"components[{idx}].weight_percent")
        max_score = _parse_number(required(item, "max_score"), f"components[{idx}].max_score")
        is_completed = require_bool(item, "is_completed")
        data_source = require_enum(item, "data_source", DATA_SOURCES)

        earned_raw = item.get("earned_score")
        earned_score: Decimal | None = None
        if earned_raw is not None:
            earned_score = _parse_number(earned_raw, f"components[{idx}].earned_score")

        parsed.append(
            GradeComponentInput(
                name=name,
                weight_percent=weight_percent,
                max_score=max_score,
                earned_score=earned_score,
                is_completed=is_completed,
                data_source=data_source,
            )
        )
    return parsed


def serialize_grade_goal(goal: GradeGoal) -> dict:
    """Tuần tự hóa GradeGoal sang GradeGoalResponse."""
    return {
        "id": str(goal.id),
        "course_id": goal.course_id,
        "scope_type": goal.scope_type,
        "quiz_group_id": goal.quiz_group_id,
        "target_score": float(goal.target_score),
        "max_scale": float(goal.max_scale),
        "grading_rule": goal.grading_rule,
        "data_source": goal.data_source,
        "updated_at": goal.updated_at.isoformat(),
    }
