"""Integration tests for UC10 Learning Analyses / Recommendations."""

from __future__ import annotations

from uuid import UUID

import sqlalchemy as sa

from student_assistant.extensions import db
from student_assistant.modules.recommendations.models import LearningAnalysis


def test_learning_analysis_requires_consent_and_persists_in_db(client, e2e_app, seed_data, auth_headers):
    headers_a = auth_headers(seed_data["session_a"]["token"])
    headers_b = auth_headers(seed_data["session_b"]["token"])

    payload = {
        "course_id": "INT3306",
        "focus_topic": "API Gateway",
        "evidence": [
            {
                "external_quiz_id": "quiz-midterm-01",
                "question_number": 1,
                "topic_name": "API Gateway",
                "question_text": "Vai trò API Gateway?",
                "student_answer": "Định tuyến request.",
                "official_points": 0.5,
                "max_points": 1.0,
                "data_source": "PORTAL",
            }
        ],
    }

    denied = client.post("/api/v1/learning-analyses", headers=headers_b, json=payload)
    assert denied.status_code == 403

    created = client.post("/api/v1/learning-analyses", headers=headers_a, json=payload)
    assert created.status_code == 201
    analysis = created.get_json()
    analysis_id = analysis["id"]
    assert analysis["has_sufficient_data"] is True
    assert len(analysis["recommendations"]) >= 1
    assert analysis["recommendations"][0]["observed_evidence"]

    fetched = client.get(f"/api/v1/learning-analyses/{analysis_id}", headers=headers_a)
    assert fetched.status_code == 200
    assert fetched.get_json()["id"] == analysis_id

    isolated = client.get(f"/api/v1/learning-analyses/{analysis_id}", headers=headers_b)
    assert isolated.status_code == 404

    with e2e_app.app_context():
        db_row = db.session.scalar(sa.select(LearningAnalysis).where(LearningAnalysis.id == UUID(analysis_id)))
        assert db_row is not None
