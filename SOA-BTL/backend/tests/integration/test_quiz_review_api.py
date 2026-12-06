"""PostgreSQL integration tests for QuizReviews (UC06) and CommentSuggestions (UC07)."""

import pytest

HEADER = "X-Session-Token"


class StubQuizAI:
    def evaluate_quiz(self, ai_input):
        return {
            "items": [
                {
                    "question_number": item["question_number"],
                    "ai_estimated_points": item["max_points"] if item["correct_answer_or_rubric"] else None,
                    "explanation": f"Nhận xét cho câu {item['question_number']}",
                    "assessment_limitations": None,
                }
                for item in ai_input["items"]
            ],
            "overall_limitations": None,
        }


class StubCommentAI:
    def suggest_comment(self, ai_input):
        nums = ", ".join(str(item["question_number"]) for item in ai_input["items"])
        return {"suggested_content": f"Kính gửi Thầy/Cô, em xin phép hỏi về câu {nums}."}


def _create_session(client) -> str:
    resp = client.post("/api/v1/client-sessions")
    assert resp.status_code == 201
    return resp.get_json()["session_token"]


def _grant_consent(client, token: str, category: str, purpose: str, courses: list[str], granted: bool = True):
    resp = client.put(
        "/api/v1/consents",
        headers={HEADER: token},
        json={
            "data_category": category,
            "purpose": purpose,
            "is_granted": granted,
            "scope": {"type": "SELECTED_COURSES", "course_ids": courses},
        },
    )
    assert resp.status_code == 200


def test_quiz_review_and_comment_suggestion_portal_lifecycle(postgres_app, api_client):
    postgres_app.config["QUIZ_REVIEW_AI"] = StubQuizAI()
    postgres_app.config["COMMENT_AI"] = StubCommentAI()
    try:
        token = _create_session(api_client)
        payload = {
            "course_id": "INT3306",
            "external_quiz_id": "quiz_01",
            "quiz_title": "Quiz giữa kỳ",
            "quiz_status": "GRADED",
            "is_complete_attempt": True,
            "data_source": "PORTAL",
            "portal_official_score": 0.5,
            "portal_max_score": 1.0,
            "items": [
                {
                    "question_number": 4,
                    "question_type": "ESSAY",
                    "question_text": "Vai trò API Gateway?",
                    "student_answer": "Routing và auth.",
                    "correct_answer_or_rubric": "Routing (0.5), Auth (0.5)",
                    "official_points": 0.5,
                    "max_points": 1.0,
                }
            ],
        }

        assert api_client.post("/api/v1/quiz-reviews", headers={HEADER: token}, json=payload).status_code == 403

        _grant_consent(api_client, token, "QUIZ_SUBMISSIONS", "QUIZ_REVIEW", ["INT3306"], True)
        # Missing GRADE_BOOK consent when portal_official_score is supplied
        assert api_client.post("/api/v1/quiz-reviews", headers={HEADER: token}, json=payload).status_code == 403

        _grant_consent(api_client, token, "GRADE_BOOK", "QUIZ_REVIEW", ["INT3306"], True)
        created = api_client.post("/api/v1/quiz-reviews", headers={HEADER: token}, json=payload)
        assert created.status_code == 201, created.get_json()
        review = created.get_json()
        assert review["assessment_status"] == "COMPLETE"
        assert review["items"][0]["is_discrepant"] is True

        # Comment suggestion needs COMMENT_SUGGESTION consent
        suggest_url = f"/api/v1/quiz-reviews/{review['id']}/comment-suggestions"
        suggest_body = {"purpose": "REQUEST_REGRADE", "tone": "FORMAL", "question_numbers": [4]}
        assert api_client.post(suggest_url, headers={HEADER: token}, json=suggest_body).status_code == 403

        _grant_consent(api_client, token, "QUIZ_SUBMISSIONS", "COMMENT_SUGGESTION", ["INT3306"], True)
        _grant_consent(api_client, token, "GRADE_BOOK", "COMMENT_SUGGESTION", ["INT3306"], True)
        suggested = api_client.post(suggest_url, headers={HEADER: token}, json=suggest_body)
        assert suggested.status_code == 200, suggested.get_json()
        assert "câu 4" in suggested.get_json()["suggested_content"]

        # Revoking QUIZ_REVIEW blocks reading the saved review
        _grant_consent(api_client, token, "QUIZ_SUBMISSIONS", "QUIZ_REVIEW", ["INT3306"], False)
        assert api_client.get(f"/api/v1/quiz-reviews/{review['id']}", headers={HEADER: token}).status_code == 403
    finally:
        postgres_app.config.pop("QUIZ_REVIEW_AI", None)
        postgres_app.config.pop("COMMENT_AI", None)
