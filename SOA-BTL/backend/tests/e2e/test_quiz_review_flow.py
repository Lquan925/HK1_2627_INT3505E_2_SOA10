"""Integration tests for UC06 Quiz Review evaluation and persistence."""

from __future__ import annotations

from uuid import UUID

import sqlalchemy as sa

from student_assistant.extensions import db
from student_assistant.modules.quiz_review.models import QuizReview, QuizReviewItem


def test_quiz_review_requires_valid_session_and_consent_for_portal(client, seed_data, auth_headers):
    unauth = client.post("/api/v1/quiz-reviews", json={})
    assert unauth.status_code == 401

    headers_b = auth_headers(seed_data["session_b"]["token"])
    no_consent = client.post(
        "/api/v1/quiz-reviews",
        headers=headers_b,
        json={
            "course_id": "INT3306",
            "external_quiz_id": "quiz-no-consent",
            "quiz_title": "Quiz chưa cấp quyền",
            "quiz_status": "GRADED",
            "data_source": "PORTAL",
            "is_complete_attempt": True,
            "items": [
                {
                    "question_number": 1,
                    "question_type": "MULTIPLE_CHOICE",
                    "question_text": "SOA viết tắt của cụm từ nào?",
                    "student_answer": "Service-Oriented Architecture",
                    "correct_answer_or_rubric": "Service-Oriented Architecture",
                    "official_points": 1.0,
                    "max_points": 1.0,
                }
            ],
        },
    )
    assert no_consent.status_code == 403


def test_create_and_get_complete_quiz_review_persists_in_db(client, e2e_app, seed_data, auth_headers):
    headers_a = auth_headers(seed_data["session_a"]["token"])
    headers_b = auth_headers(seed_data["session_b"]["token"])

    create_resp = client.post(
        "/api/v1/quiz-reviews",
        headers=headers_a,
        json={
            "course_id": "INT3306",
            "external_quiz_id": "quiz-midterm-01",
            "quiz_title": "Kiểm tra giữa kỳ 1",
            "quiz_status": "GRADED",
            "data_source": "PORTAL",
            "is_complete_attempt": True,
            "portal_official_score": 0.5,
            "portal_max_score": 1.0,
            "items": [
                {
                    "question_number": 1,
                    "question_type": "ESSAY",
                    "question_text": "Trình bày vai trò API Gateway trong Microservices.",
                    "student_answer": "API Gateway là điểm vào duy nhất giúp định tuyến và xác thực.",
                    "correct_answer_or_rubric": "Nêu được định tuyến và xác thực (1.0đ).",
                    "official_points": 0.5,
                    "max_points": 1.0,
                }
            ],
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.get_json()
    review_id = created["id"]
    assert created["assessment_status"] == "COMPLETE"
    assert created["has_complete_rubric"] is True
    assert float(created["official_total_score"]) == 0.5
    assert float(created["ai_estimated_total_score"]) == 1.0
    assert created["items"][0]["is_discrepant"] is True
    assert created["disclaimer"]

    get_resp = client.get(f"/api/v1/quiz-reviews/{review_id}", headers=headers_a)
    assert get_resp.status_code == 200
    assert get_resp.get_json()["id"] == review_id

    isolated_resp = client.get(f"/api/v1/quiz-reviews/{review_id}", headers=headers_b)
    assert isolated_resp.status_code == 404

    suggest_resp = client.post(
        f"/api/v1/quiz-reviews/{review_id}/comment-suggestions",
        headers=headers_a,
        json={
            "purpose": "REQUEST_REGRADE",
            "tone": "FORMAL",
            "question_numbers": [1],
            "student_note": "Em đã nêu định tuyến và xác thực ạ.",
        },
    )
    assert suggest_resp.status_code == 200
    assert "suggested_content" in suggest_resp.get_json()

    with e2e_app.app_context():
        db_review = db.session.scalar(sa.select(QuizReview).where(QuizReview.id == UUID(review_id)))
        assert db_review is not None
        db_items = db.session.scalars(
            sa.select(QuizReviewItem).where(QuizReviewItem.review_id == UUID(review_id))
        ).all()
        assert len(db_items) == 1


def test_missing_rubric_forces_qualitative_only_without_estimated_score(client, seed_data, auth_headers):
    headers_a = auth_headers(seed_data["session_a"]["token"])
    resp = client.post(
        "/api/v1/quiz-reviews",
        headers=headers_a,
        json={
            "course_id": "INT3306",
            "external_quiz_id": "quiz-no-rubric",
            "quiz_title": "Quiz thiếu rubric",
            "quiz_status": "GRADED",
            "data_source": "MANUAL",
            "is_complete_attempt": True,
            "items": [
                {
                    "question_number": 1,
                    "question_type": "ESSAY",
                    "question_text": "Giải thích ưu điểm của loose coupling.",
                    "student_answer": "Giúp thay đổi từng dịch vụ độc lập.",
                    "correct_answer_or_rubric": None,
                    "official_points": 0.75,
                    "max_points": 1.0,
                }
            ],
        },
    )
    assert resp.status_code == 201
    body = resp.get_json()
    assert body["assessment_status"] == "QUALITATIVE_ONLY"
    assert body["has_complete_rubric"] is False
    assert body["ai_estimated_total_score"] is None
    assert body["items"][0]["ai_estimated_points"] is None
    assert body["items"][0]["is_discrepant"] is None


def test_rejects_invalid_quiz_points_above_max(client, seed_data, auth_headers):
    headers_a = auth_headers(seed_data["session_a"]["token"])
    resp = client.post(
        "/api/v1/quiz-reviews",
        headers=headers_a,
        json={
            "course_id": "INT3306",
            "external_quiz_id": "quiz-invalid-pts",
            "quiz_title": "Quiz lỗi điểm",
            "quiz_status": "GRADED",
            "data_source": "MANUAL",
            "is_complete_attempt": True,
            "items": [
                {
                    "question_number": 1,
                    "question_type": "MULTIPLE_CHOICE",
                    "question_text": "Câu hỏi 1",
                    "student_answer": "A",
                    "correct_answer_or_rubric": "A",
                    "official_points": 2.0,
                    "max_points": 1.0,
                }
            ],
        },
    )
    assert resp.status_code == 422
    assert resp.get_json()["error_code"] == "INVALID_QUIZ_SCORE"
