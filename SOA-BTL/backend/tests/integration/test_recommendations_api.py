"""PostgreSQL integration tests for LearningAnalyses / Recommendations (UC10)."""

HEADER = "X-Session-Token"


class StubRecommendationAI:
    def analyze_learning(self, ai_input):
        return {
            "has_sufficient_data": True,
            "data_limitations": None,
            "recommendations": [
                {
                    "priority_rank": 1,
                    "topic_name": "HTTP Status Codes",
                    "weakness_reason": "Nhầm 400 và 422 ở câu 2.",
                    "study_advice": "Ôn lại quy ước status code trong OpenAPI.",
                    "observed_evidence": ["Câu 2 quiz_01 đạt 0/1 điểm."],
                    "ai_inference": "Cần phân biệt lỗi cú pháp (400) và lỗi nghiệp vụ (422).",
                    "related_document_id": None,
                    "related_document_note": "Chưa đính kèm tài liệu.",
                }
            ],
        }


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


def test_learning_analysis_portal_consent_and_persistence(postgres_app, api_client):
    postgres_app.config["RECOMMENDATION_AI"] = StubRecommendationAI()
    try:
        token = _create_session(api_client)
        payload = {
            "course_id": "INT3306",
            "focus_topic": "RESTful API",
            "evidence": [
                {
                    "external_quiz_id": "quiz_01",
                    "question_number": 2,
                    "topic_name": "HTTP Status Codes",
                    "question_text": "Khi nào trả về 422?",
                    "student_answer": "Khi sai JSON syntax.",
                    "official_points": 0,
                    "max_points": 1,
                    "data_source": "PORTAL",
                }
            ],
        }

        assert api_client.post("/api/v1/learning-analyses", headers={HEADER: token}, json=payload).status_code == 403

        _grant_consent(api_client, token, "QUIZ_SUBMISSIONS", "LEARNING_ANALYSIS", ["INT3306"], True)
        created = api_client.post("/api/v1/learning-analyses", headers={HEADER: token}, json=payload)
        assert created.status_code == 201, created.get_json()
        analysis = created.get_json()
        assert analysis["has_sufficient_data"] is True
        assert analysis["recommendations"][0]["observed_evidence"] == ["Câu 2 quiz_01 đạt 0/1 điểm."]

        fetched = api_client.get(f"/api/v1/learning-analyses/{analysis['id']}", headers={HEADER: token})
        assert fetched.status_code == 200

        _grant_consent(api_client, token, "QUIZ_SUBMISSIONS", "LEARNING_ANALYSIS", ["INT3306"], False)
        assert api_client.get(f"/api/v1/learning-analyses/{analysis['id']}", headers={HEADER: token}).status_code == 403
    finally:
        postgres_app.config.pop("RECOMMENDATION_AI", None)
