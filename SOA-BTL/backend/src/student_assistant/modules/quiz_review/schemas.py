"""Kiểm tra và tuần tự hóa dữ liệu cho module quiz_review (UC06)."""

from dataclasses import dataclass
from datetime import timezone
from decimal import Decimal, InvalidOperation
import math
from uuid import UUID

from ...errors import bad_request, unprocessable
from ...shared.validation import require_bool, require_enum, require_string, required
from .models import QuizReview, QuizReviewItem

QUESTION_TYPES = ("MULTIPLE_CHOICE", "ESSAY")
DATA_SOURCES = ("PORTAL", "MANUAL")


@dataclass(frozen=True)
class QuizItemInput:
    question_number: int
    question_type: str
    question_text: str
    student_answer: str
    correct_answer_or_rubric: str | None
    official_points: Decimal
    max_points: Decimal


@dataclass(frozen=True)
class CreateQuizReviewInput:
    course_id: str
    external_quiz_id: str
    quiz_title: str
    items: list[QuizItemInput]
    portal_attempt_id: str | None
    quiz_status: str
    data_source: str
    is_complete_attempt: bool
    portal_official_score: Decimal | None
    portal_max_score: Decimal | None


def _parse_number(value, field: str) -> Decimal:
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


def _optional_number(body: dict, field: str) -> Decimal | None:
    value = body.get(field)
    if value is None:
        return None
    return _parse_number(value, field)


def _optional_text(body: dict, field: str, max_length: int = 4000) -> str | None:
    value = body.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        raise bad_request(f"Trường '{field}' phải là chuỗi hoặc null.", {"invalid_fields": [field]})
    if "\x00" in value:
        raise bad_request(f"Trường '{field}' chứa ký tự điều khiển không hợp lệ.", {"invalid_fields": [field]})
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > max_length:
        raise bad_request(f"Trường '{field}' vượt quá {max_length} ký tự.", {"invalid_fields": [field]})
    return cleaned


def parse_uuid(raw_id: str, field: str = "review_id") -> UUID:
    try:
        return UUID(str(raw_id))
    except (ValueError, TypeError) as exc:
        raise bad_request(f"Tham số '{field}' phải là UUID hợp lệ.", {"invalid_fields": [field]}) from exc


def parse_list_query(args) -> tuple[str | None, int, int]:
    course_id_raw = args.get("course_id")
    course_id: str | None = None
    if course_id_raw is not None:
        if "\x00" in course_id_raw:
            raise bad_request("Tham số 'course_id' chứa ký tự không hợp lệ.", {"invalid_fields": ["course_id"]})
        course_id = course_id_raw.strip()
        if not course_id or len(course_id) > 255:
            raise bad_request("Tham số 'course_id' phải dài từ 1 đến 255 ký tự.", {"invalid_fields": ["course_id"]})
    limit = _parse_int_arg(args.get("limit"), "limit", 50, 1, 100)
    offset = _parse_int_arg(args.get("offset"), "offset", 0, 0, 2_147_483_647)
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


def parse_create_quiz_review(body: dict) -> CreateQuizReviewInput:
    course_id = require_string(body, "course_id", min_length=1, max_length=255).strip()
    external_quiz_id = require_string(body, "external_quiz_id", min_length=1, max_length=255).strip()
    quiz_title = require_string(body, "quiz_title", min_length=1, max_length=500).strip()
    if not course_id or not external_quiz_id or not quiz_title:
        raise bad_request("Các trường định danh quiz không được chỉ chứa khoảng trắng.")

    quiz_status_raw = required(body, "quiz_status")
    if not isinstance(quiz_status_raw, str):
        raise bad_request("Trường 'quiz_status' phải là chuỗi.", {"invalid_fields": ["quiz_status"]})
    if quiz_status_raw != "GRADED":
        raise unprocessable(
            "QUIZ_NOT_GRADED",
            "Chỉ hỗ trợ đánh giá bài quiz đã có kết quả chấm (GRADED).",
            {"quiz_status": quiz_status_raw},
        )

    is_complete_attempt = require_bool(body, "is_complete_attempt")
    data_source = "PORTAL" if "data_source" not in body else require_enum(body, "data_source", DATA_SOURCES)
    portal_attempt_id = _optional_text(body, "portal_attempt_id", 255)
    portal_official_score = _optional_number(body, "portal_official_score")
    portal_max_score = _optional_number(body, "portal_max_score")

    if portal_max_score is not None and portal_max_score <= Decimal("0"):
        raise unprocessable(
            "INVALID_QUIZ_SCORE",
            "Thang điểm tối đa 'portal_max_score' phải lớn hơn 0.",
            {"invalid_fields": ["portal_max_score"]},
        )
    if portal_official_score is not None:
        if portal_official_score < Decimal("0"):
            raise unprocessable(
                "INVALID_QUIZ_SCORE",
                "Điểm 'portal_official_score' không được âm.",
                {"invalid_fields": ["portal_official_score"]},
            )
        if portal_max_score is not None and portal_official_score > portal_max_score:
            raise unprocessable(
                "INVALID_QUIZ_SCORE",
                "Điểm 'portal_official_score' không được vượt quá 'portal_max_score'.",
                {"invalid_fields": ["portal_official_score"]},
            )

    raw_items = required(body, "items")
    if not isinstance(raw_items, list) or not 1 <= len(raw_items) <= 200:
        raise bad_request("Trường 'items' phải là mảng từ 1 đến 200 câu hỏi.", {"invalid_fields": ["items"]})

    items: list[QuizItemInput] = []
    seen_numbers: set[int] = set()
    for idx, raw_item in enumerate(raw_items):
        if not isinstance(raw_item, dict):
            raise bad_request(f"Phần tử items[{idx}] phải là object.", {"invalid_fields": [f"items[{idx}]"]})
        q_num = required(raw_item, "question_number")
        if isinstance(q_num, bool) or not isinstance(q_num, int) or q_num < 1:
            raise bad_request(
                f"Trường 'items[{idx}].question_number' phải là số nguyên >= 1.",
                {"invalid_fields": [f"items[{idx}].question_number"]},
            )
        if q_num in seen_numbers:
            raise unprocessable(
                "DUPLICATE_QUESTION_NUMBER",
                f"Số câu hỏi {q_num} bị trùng lặp.",
                {"question_number": q_num},
            )
        seen_numbers.add(q_num)

        q_type = require_enum(raw_item, "question_type", QUESTION_TYPES)
        q_text = require_string(raw_item, "question_text", min_length=1).strip()
        if not q_text:
            raise bad_request(
                f"Trường 'items[{idx}].question_text' không được trống.",
                {"invalid_fields": [f"items[{idx}].question_text"]},
            )
        student_answer = required(raw_item, "student_answer")
        if not isinstance(student_answer, str) or "\x00" in student_answer or len(student_answer) > 16_000:
            raise bad_request(
                f"Trường 'items[{idx}].student_answer' phải là chuỗi hợp lệ tối đa 16000 ký tự.",
                {"invalid_fields": [f"items[{idx}].student_answer"]},
            )
        rubric = _optional_text(raw_item, "correct_answer_or_rubric", 8000)
        official_points = _parse_number(required(raw_item, "official_points"), f"items[{idx}].official_points")
        max_points = _parse_number(required(raw_item, "max_points"), f"items[{idx}].max_points")

        if max_points <= Decimal("0"):
            raise unprocessable(
                "INVALID_QUIZ_SCORE",
                f"Điểm tối đa câu {q_num} phải lớn hơn 0.",
                {"invalid_fields": [f"items[{idx}].max_points"]},
            )
        if official_points < Decimal("0") or official_points > max_points:
            raise unprocessable(
                "INVALID_QUIZ_SCORE",
                f"Điểm chính thức câu {q_num} phải nằm trong [0, max_points].",
                {"invalid_fields": [f"items[{idx}].official_points"]},
            )
        items.append(
            QuizItemInput(
                question_number=q_num,
                question_type=q_type,
                question_text=q_text,
                student_answer=student_answer,
                correct_answer_or_rubric=rubric,
                official_points=official_points,
                max_points=max_points,
            )
        )

    return CreateQuizReviewInput(
        course_id=course_id,
        external_quiz_id=external_quiz_id,
        quiz_title=quiz_title,
        items=items,
        portal_attempt_id=portal_attempt_id,
        quiz_status=quiz_status_raw,
        data_source=data_source,
        is_complete_attempt=is_complete_attempt,
        portal_official_score=portal_official_score,
        portal_max_score=portal_max_score,
    )


def _timestamp(value) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def serialize_quiz_item(item: QuizReviewItem) -> dict:
    return {
        "id": str(item.id),
        "question_number": item.question_number,
        "official_points": float(item.official_points),
        "ai_estimated_points": float(item.ai_estimated_points) if item.ai_estimated_points is not None else None,
        "is_discrepant": item.is_discrepant,
        "explanation": item.explanation,
        "max_points": float(item.max_points),
        "assessment_limitations": item.assessment_limitations,
    }


def serialize_quiz_review(review: QuizReview, items: list[QuizReviewItem]) -> dict:
    return {
        "id": str(review.id),
        "course_id": review.course_id,
        "quiz_title": review.quiz_title,
        "disclaimer": review.disclaimer,
        "official_total_score": float(review.official_total_score) if review.official_total_score is not None else None,
        "ai_estimated_total_score": (
            float(review.ai_estimated_total_score) if review.ai_estimated_total_score is not None else None
        ),
        "has_complete_rubric": review.has_complete_rubric,
        "items": [serialize_quiz_item(item) for item in items],
        "created_at": _timestamp(review.created_at),
        "external_quiz_id": review.external_quiz_id,
        "portal_attempt_id": review.portal_attempt_id,
        "assessment_status": review.assessment_status,
        "portal_official_score": float(review.portal_official_score) if review.portal_official_score is not None else None,
        "portal_max_score": float(review.portal_max_score) if review.portal_max_score is not None else None,
        "data_source": review.data_source,
        "assessment_limitations": review.assessment_limitations,
    }
