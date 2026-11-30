"""Integration tests for ClientSessions, Consents, and session isolation (UC02)."""

from __future__ import annotations


def test_missing_session_token_returns_401(client):
    consents_resp = client.get("/api/v1/consents")
    assert consents_resp.status_code == 401

    docs_resp = client.get("/api/v1/documents")
    assert docs_resp.status_code == 401
    body = docs_resp.get_json()
    assert body["error_code"]
    assert body["message"]


def test_create_session_and_grant_then_revoke_consent(client, auth_headers):
    create_resp = client.post("/api/v1/client-sessions")
    assert create_resp.status_code == 201
    session_payload = create_resp.get_json()
    assert session_payload["client_session_id"]
    assert len(session_payload["session_token"]) >= 32
    assert session_payload["expires_at"]

    token = session_payload["session_token"]
    headers = auth_headers(token)

    grant_resp = client.put(
        "/api/v1/consents",
        headers=headers,
        json={
            "data_category": "COURSE_DOCUMENTS",
            "purpose": "KNOWLEDGE_QA",
            "is_granted": True,
            "scope": {
                "type": "SELECTED_COURSES",
                "course_ids": ["INT3306"],
            },
        },
    )
    assert grant_resp.status_code == 200
    granted = grant_resp.get_json()
    assert granted["data_category"] == "COURSE_DOCUMENTS"
    assert granted["purpose"] == "KNOWLEDGE_QA"
    assert granted["is_granted"] is True
    assert granted["scope"]["type"] == "SELECTED_COURSES"
    assert granted["scope"]["course_ids"] == ["INT3306"]

    list_resp = client.get("/api/v1/consents", headers=headers)
    assert list_resp.status_code == 200
    consents = list_resp.get_json()
    assert any(
        item["data_category"] == "COURSE_DOCUMENTS"
        and item["purpose"] == "KNOWLEDGE_QA"
        and item["is_granted"] is True
        for item in consents
    )

    revoke_resp = client.put(
        "/api/v1/consents",
        headers=headers,
        json={
            "data_category": "COURSE_DOCUMENTS",
            "purpose": "KNOWLEDGE_QA",
            "is_granted": False,
            "scope": {
                "type": "SELECTED_COURSES",
                "course_ids": ["INT3306"],
            },
        },
    )
    assert revoke_resp.status_code == 200
    assert revoke_resp.get_json()["is_granted"] is False


def test_revoke_current_session_invalidates_token(client, auth_headers):
    create_resp = client.post("/api/v1/client-sessions")
    assert create_resp.status_code == 201
    token = create_resp.get_json()["session_token"]
    headers = auth_headers(token)

    delete_resp = client.delete("/api/v1/client-sessions/current", headers=headers)
    assert delete_resp.status_code == 204

    reused_resp = client.get("/api/v1/consents", headers=headers)
    assert reused_resp.status_code == 401


def test_session_isolation_blocks_session_b_from_session_a_resources(client, seed_data, auth_headers):
    headers_b = auth_headers(seed_data["session_b"]["token"])
    doc_a_id = seed_data["documents"]["INT3306"]["document_id"]
    chunk_a_id = seed_data["documents"]["INT3306"]["chunk_ids"][0]
    goal_a_id = seed_data["grade_goal_id"]

    chunk_resp = client.get(
        f"/api/v1/documents/{doc_a_id}/chunks/{chunk_a_id}",
        headers=headers_b,
    )
    assert chunk_resp.status_code in (403, 404)

    search_resp = client.get(
        "/api/v1/documents/search",
        query_string={"document_id": doc_a_id, "query": "SOA"},
        headers=headers_b,
    )
    assert search_resp.status_code in (403, 404)

    goal_resp = client.patch(
        f"/api/v1/grade-goals/{goal_a_id}",
        headers=headers_b,
        json={"target_score": 9.0},
    )
    assert goal_resp.status_code in (403, 404)
