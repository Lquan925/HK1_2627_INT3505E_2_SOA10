"""Unit tests for QuizReview (UC06) and CommentSuggestion (UC07) schemas and services."""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from student_assistant.errors import ApiError
from student_assistant.modules.comments.schemas import (
    parse_comment_suggestion,
    validate_question_numbers,
)
from student_assistant.modules.quiz_review.schemas import parse_create_quiz_review
from student_assistant.modules.quiz_review import service as quiz_service


def _base_payload(**overrides):
    return {
        "course_id": "INT3306",
        "external_quiz_id": "quiz_01",
        "quiz_title": "Quiz giữa kỳ",
        "quiz_status": "GRADED",
        "is_complete_attempt": True,
        "data_source": "MANUAL",
        "items": [
            {
                "question_number": 1,
                "question_type": "ESSAY",
                "question_text": "Nêu vai trò của API Gateway.",
                "student_answer": "Định tuyến và xác thực.",
                "correct_answer_or_rubric": "Định tuyến (0.5đ), xác thực (0.5đ).",
                "official_points": 0.5,
                "max_points": 1.0,
            }
        ],
        **overrides,
    }


def test_parse_quiz_review_rejects_non_graded_and_duplicate_numbers():
    with pytest.raises(ApiError) as exc_info:
        parse_create_quiz_review(_base_payload(quiz_status="SUBMITTED"))
    assert exc_info.value.status_code == 422
    assert exc_info.value.error_code == "QUIZ_NOT_GRADED"

    dup_items = [_base_payload()["items"][0], {**_base_payload()["items"][0]}]
    with pytest.raises(ApiError) as exc_info:
        parse_create_quiz_review(_base_payload(items=dup_items))
    assert exc_info.value.status_code == 422
    assert exc_info.value.error_code == "DUPLICATE_QUESTION_NUMBER"


def test_parse_quiz_review_validates_scores():
    bad_item = {**_base_payload()["items"][0], "official_points": 1.5, "max_points": 1.0}
    with pytest.raises(ApiError) as exc_info:
        parse_create_quiz_review(_base_payload(items=[bad_item]))
    assert exc_info.value.status_code == 422
    assert exc_info.value.error_code == "INVALID_QUIZ_SCORE"


def test_missing_rubric_forces_qualitative_only_without_numeric_ai_score(monkeypatch):
    item_no_rubric = {**_base_payload()["items"][0], "correct_answer_or_rubric": None}
    payload = parse_create_quiz_review(_base_payload(items=[item_no_rubric]))

    monkeypatch.setattr(quiz_service, "db", SimpleNamespace(session=SimpleNamespace(rollback=lambda: None)))
    monkeypatch.setattr(quiz_service, "is_active_session", lambda _owner: True)
    monkeypatch.setattr(
        quiz_service,
        "_evaluate_with_ai",
        lambda _p: {
            "items": [
                {
                    "question_number": 1,
                    "ai_estimated_points": 0.9,  # Must be stripped because rubric is missing!
                    "explanation": "Bài làm ngắn gọn, cần thêm chi tiết.",
                    "assessment_limitations": None,
                }
            ],
            "overall_limitations": None,
        },
    )
    captured = {}

    def fake_create(review, items):
        captured["review"] = review
        captured["items"] = items
        return review, items

    monkeypatch.setattr(quiz_service.repository, "create_review", fake_create)
    review, items = quiz_service.create_review(uuid4(), payload)

    assert review.assessment_status == "QUALITATIVE_ONLY"
    assert review.ai_estimated_total_score is None
    assert review.has_complete_rubric is False
    assert items[0].ai_estimated_points is None
    assert items[0].is_discrepant is None
    assert "Thiếu đáp án" in items[0].assessment_limitations


def test_comment_suggestion_validation_rejects_foreign_question_numbers():
    parsed = parse_comment_suggestion({"purpose": "REQUEST_REGRADE", "tone": "FORMAL", "question_numbers": [1, 3]})
    assert parsed.question_numbers == [1, 3]
    with pytest.raises(ApiError) as exc_info:
        validate_question_numbers([1, 3], {1, 2})
    assert exc_info.value.status_code == 422
    assert exc_info.value.error_code == "INVALID_QUESTION_NUMBERS"
