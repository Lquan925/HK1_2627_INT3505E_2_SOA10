"""Integration tests for GradePlanning goals and stateless calculation (UC08, UC09)."""

from __future__ import annotations

import sqlalchemy as sa

from student_assistant.extensions import db
from student_assistant.modules.grade_planning.models import GradeGoal


def test_create_get_and_patch_grade_goal_persists_in_db(client, e2e_app, seed_data, auth_headers):
    headers_a = auth_headers(seed_data["session_a"]["token"])

    create_resp = client.post(
        "/api/v1/grade-goals",
        headers=headers_a,
        json={
            "course_id": "INT2203",
            "scope_type": "COURSE_FINAL",
            "target_score": 8.0,
            "max_scale": 10.0,
            "grading_rule": "WEIGHTED_AVERAGE",
            "data_source": "MANUAL",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.get_json()
    goal_id = created["id"]
    assert created["course_id"] == "INT2203"
    assert float(created["target_score"]) == 8.0

    list_resp = client.get(
        "/api/v1/grade-goals",
        query_string={"course_id": "INT2203"},
        headers=headers_a,
    )
    assert list_resp.status_code == 200
    goals = list_resp.get_json()
    assert any(item["id"] == goal_id for item in goals)

    patch_resp = client.patch(
        f"/api/v1/grade-goals/{goal_id}",
        headers=headers_a,
        json={"target_score": 8.75},
    )
    assert patch_resp.status_code == 200
    assert float(patch_resp.get_json()["target_score"]) == 8.75

    with e2e_app.app_context():
        db_goal = db.session.scalar(sa.select(GradeGoal).where(GradeGoal.id == goal_id))
        assert db_goal is not None
        assert float(db_goal.target_score) == 8.75


def test_create_grade_goal_rejects_target_above_max_scale(client, seed_data, auth_headers):
    headers_a = auth_headers(seed_data["session_a"]["token"])
    resp = client.post(
        "/api/v1/grade-goals",
        headers=headers_a,
        json={
            "course_id": "INT2203",
            "scope_type": "QUIZ_AVERAGE",
            "quiz_group_id": "quiz-group-invalid",
            "target_score": 11.0,
            "max_scale": 10.0,
            "grading_rule": "WEIGHTED_AVERAGE",
            "data_source": "MANUAL",
        },
    )
    assert resp.status_code in (400, 422)


def test_calculate_grade_rejects_invalid_weights_and_missing_completed_score(client, seed_data, auth_headers):
    headers_a = auth_headers(seed_data["session_a"]["token"])
    goal_id = seed_data["grade_goal_id"]

    # Total weight = 80 != 100 -> 422 INVALID_GRADE_WEIGHTS
    bad_weight_resp = client.post(
        f"/api/v1/grade-goals/{goal_id}/calculate",
        headers=headers_a,
        json={
            "components": [
                {
                    "name": "Giữa kỳ",
                    "weight_percent": 30,
                    "max_score": 10,
                    "earned_score": 8.0,
                    "is_completed": True,
                    "data_source": "MANUAL",
                },
                {
                    "name": "Cuối kỳ",
                    "weight_percent": 50,
                    "max_score": 10,
                    "earned_score": None,
                    "is_completed": False,
                    "data_source": "MANUAL",
                },
            ]
        },
    )
    assert bad_weight_resp.status_code == 422
    assert bad_weight_resp.get_json()["error_code"] == "INVALID_GRADE_WEIGHTS"

    # Completed component missing earned_score -> 422 INSUFFICIENT_GRADE_DATA
    missing_score_resp = client.post(
        f"/api/v1/grade-goals/{goal_id}/calculate",
        headers=headers_a,
        json={
            "components": [
                {
                    "name": "Giữa kỳ",
                    "weight_percent": 40,
                    "max_score": 10,
                    "earned_score": None,
                    "is_completed": True,
                    "data_source": "MANUAL",
                },
                {
                    "name": "Cuối kỳ",
                    "weight_percent": 60,
                    "max_score": 10,
                    "earned_score": None,
                    "is_completed": False,
                    "data_source": "MANUAL",
                },
            ]
        },
    )
    assert missing_score_resp.status_code == 422
    assert missing_score_resp.get_json()["error_code"] == "INSUFFICIENT_GRADE_DATA"


def test_calculate_grade_detects_infeasible_goal(client, seed_data, auth_headers):
    headers_a = auth_headers(seed_data["session_a"]["token"])
    goal_id = seed_data["grade_goal_id"]  # target_score=8.5, max_scale=10.0

    resp = client.post(
        f"/api/v1/grade-goals/{goal_id}/calculate",
        headers=headers_a,
        json={
            "components": [
                {
                    "name": "Thành phần đã chấm",
                    "weight_percent": 60,
                    "max_score": 10,
                    "earned_score": 4.0,
                    "is_completed": True,
                    "data_source": "PORTAL",
                },
                {
                    "name": "Cuối kỳ",
                    "weight_percent": 40,
                    "max_score": 10,
                    "earned_score": None,
                    "is_completed": False,
                    "data_source": "MANUAL",
                },
            ]
        },
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["goal_id"] == goal_id
    assert body["is_feasible"] is False
    assert float(body["max_possible_final_score"]) < 8.5
