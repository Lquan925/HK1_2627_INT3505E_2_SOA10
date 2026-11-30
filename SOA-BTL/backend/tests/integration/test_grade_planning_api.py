"""Kiểm thử tích hợp API grade_planning trên PostgreSQL thật (UC08, UC09)."""

import pytest

HEADER = "X-Session-Token"


def _create_session(client) -> str:
    response = client.post("/api/v1/client-sessions")
    assert response.status_code == 201
    return response.get_json()["session_token"]


def _grant_grade_consent(client, token: str, course_ids: list[str], is_granted: bool = True):
    response = client.put(
        "/api/v1/consents",
        headers={HEADER: token},
        json={
            "data_category": "GRADE_BOOK",
            "purpose": "GRADE_PLANNING",
            "is_granted": is_granted,
            "scope": {"type": "SELECTED_COURSES", "course_ids": course_ids},
        },
    )
    assert response.status_code == 200


def test_grade_planning_requires_valid_session(api_client):
    assert api_client.get("/api/v1/grade-planning/grade-goals").status_code == 401
    assert api_client.post("/api/v1/grade-planning/grade-goals", json={}).status_code == 401


def test_create_list_update_and_calculate_manual_goal_flow(api_client):
    token = _create_session(api_client)

    create_resp = api_client.post(
        "/api/v1/grade-planning/grade-goals",
        headers={HEADER: token},
        json={
            "course_id": "INT3306",
            "scope_type": "QUIZ_AVERAGE",
            "quiz_group_id": "quizzes-sem-1",
            "target_score": 8.0,
            "max_scale": 10.0,
            "grading_rule": "WEIGHTED_AVERAGE",
            "data_source": "MANUAL",
        },
    )
    assert create_resp.status_code == 201
    goal = create_resp.get_json()
    goal_id = goal["id"]
    assert goal["target_score"] == pytest.approx(8.0)

    list_resp = api_client.get("/api/v1/grade-planning/grade-goals?course_id=INT3306", headers={HEADER: token})
    assert list_resp.status_code == 200
    assert len(list_resp.get_json()) == 1

    patch_resp = api_client.patch(
        f"/api/v1/grade-planning/grade-goals/{goal_id}",
        headers={HEADER: token},
        json={"target_score": 8.5},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.get_json()["target_score"] == pytest.approx(8.5)

    calc_resp = api_client.post(
        f"/api/v1/grade-planning/grade-goals/{goal_id}/calculate",
        headers={HEADER: token},
        json={
            "components": [
                {"name": "Quiz 1", "weight_percent": 50, "max_score": 10, "earned_score": 8.0, "is_completed": True, "data_source": "MANUAL"},
                {"name": "Quiz 2", "weight_percent": 50, "max_score": 10, "earned_score": None, "is_completed": False, "data_source": "MANUAL"},
            ]
        },
    )
    assert calc_resp.status_code == 200
    body = calc_resp.get_json()
    assert body["is_feasible"] is True
    assert body["required_avg_remaining_score"] == pytest.approx(9.0)
    assert body["max_possible_final_score"] == pytest.approx(9.0)


def test_duplicate_goal_returns_409(api_client):
    token = _create_session(api_client)
    payload = {
        "course_id": "INT3306",
        "scope_type": "COURSE_FINAL",
        "target_score": 8.0,
        "max_scale": 10.0,
        "grading_rule": "WEIGHTED_AVERAGE",
        "data_source": "MANUAL",
    }
    assert api_client.post("/api/v1/grade-planning/grade-goals", headers={HEADER: token}, json=payload).status_code == 201
    dup = api_client.post("/api/v1/grade-planning/grade-goals", headers={HEADER: token}, json=payload)
    assert dup.status_code == 409
    assert dup.get_json()["error_code"] == "CONFLICT"


def test_session_b_cannot_access_session_a_goal(api_client):
    token_a = _create_session(api_client)
    token_b = _create_session(api_client)

    goal = api_client.post(
        "/api/v1/grade-planning/grade-goals",
        headers={HEADER: token_a},
        json={
            "course_id": "INT3306",
            "scope_type": "COURSE_FINAL",
            "target_score": 8.0,
            "max_scale": 10.0,
            "grading_rule": "WEIGHTED_AVERAGE",
            "data_source": "MANUAL",
        },
    ).get_json()

    assert api_client.get("/api/v1/grade-planning/grade-goals", headers={HEADER: token_b}).get_json() == []
    assert api_client.patch(
        f"/api/v1/grade-planning/grade-goals/{goal['id']}",
        headers={HEADER: token_b},
        json={"target_score": 9.0},
    ).status_code == 404


def test_portal_consent_lifecycle_for_grade_goals(api_client):
    token = _create_session(api_client)
    portal_payload = {
        "course_id": "INT3306",
        "scope_type": "COURSE_FINAL",
        "target_score": 8.0,
        "max_scale": 10.0,
        "grading_rule": "WEIGHTED_AVERAGE",
        "data_source": "PORTAL",
    }

    assert api_client.post("/api/v1/grade-planning/grade-goals", headers={HEADER: token}, json=portal_payload).status_code == 403

    _grant_grade_consent(api_client, token, ["INT3306"], is_granted=True)
    create_resp = api_client.post("/api/v1/grade-planning/grade-goals", headers={HEADER: token}, json=portal_payload)
    assert create_resp.status_code == 201
    goal_id = create_resp.get_json()["id"]

    _grant_grade_consent(api_client, token, ["INT3306"], is_granted=False)
    assert api_client.get("/api/v1/grade-planning/grade-goals", headers={HEADER: token}).get_json() == []
    assert api_client.patch(
        f"/api/v1/grade-planning/grade-goals/{goal_id}",
        headers={HEADER: token},
        json={"target_score": 7.5},
    ).status_code == 403
    assert api_client.post(
        f"/api/v1/grade-planning/grade-goals/{goal_id}/calculate",
        headers={HEADER: token},
        json={
            "components": [
                {"name": "Final", "weight_percent": 100, "max_score": 10, "earned_score": None, "is_completed": False, "data_source": "MANUAL"},
            ]
        },
    ).status_code == 403


def test_calculate_validation_errors(api_client):
    token = _create_session(api_client)
    goal_id = api_client.post(
        "/api/v1/grade-planning/grade-goals",
        headers={HEADER: token},
        json={
            "course_id": "INT3306",
            "scope_type": "COURSE_FINAL",
            "target_score": 8.0,
            "max_scale": 10.0,
            "grading_rule": "WEIGHTED_AVERAGE",
            "data_source": "MANUAL",
        },
    ).get_json()["id"]

    bad_weights = api_client.post(
        f"/api/v1/grade-planning/grade-goals/{goal_id}/calculate",
        headers={HEADER: token},
        json={
            "components": [
                {"name": "Quiz 1", "weight_percent": 60, "max_score": 10, "earned_score": 8, "is_completed": True, "data_source": "MANUAL"},
            ]
        },
    )
    assert bad_weights.status_code == 422
    assert bad_weights.get_json()["error_code"] == "INVALID_GRADE_WEIGHTS"

    missing_score = api_client.post(
        f"/api/v1/grade-planning/grade-goals/{goal_id}/calculate",
        headers={HEADER: token},
        json={
            "components": [
                {"name": "Quiz 1", "weight_percent": 100, "max_score": 10, "earned_score": None, "is_completed": True, "data_source": "MANUAL"},
            ]
        },
    )
    assert missing_score.status_code == 422
    assert missing_score.get_json()["error_code"] == "INSUFFICIENT_GRADE_DATA"
