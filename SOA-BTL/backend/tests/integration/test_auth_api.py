"""Kiểm tra API phiên Extension và consent trên PostgreSQL thật."""

from datetime import datetime, timedelta, timezone

import pytest
import sqlalchemy as sa

from student_assistant.extensions import db
from student_assistant.modules.auth.models import ClientSession
from student_assistant.shared.auth import hash_token

HEADER = "X-Session-Token"


def create_session(client) -> tuple[str, dict]:
    response = client.post("/api/v1/client-sessions")
    assert response.status_code == 201
    body = response.get_json()
    return body["session_token"], body


def grant_payload(**overrides):
    payload = {
        "data_category": "COURSE_DOCUMENTS",
        "purpose": "KNOWLEDGE_QA",
        "is_granted": True,
        "scope": {"type": "SELECTED_COURSES", "course_ids": ["INT3306"]},
    }
    payload.update(overrides)
    return payload


def test_create_client_session_returns_token_and_stores_only_hash(api_client):
    token, body = create_session(api_client)

    assert len(body["session_token"]) >= 32
    assert body["client_session_id"]
    assert datetime.fromisoformat(body["expires_at"]) > datetime.now(timezone.utc)

    session = db.session.scalar(sa.select(ClientSession))
    assert session is not None
    assert session.token_hash == hash_token(token)
    assert session.token_hash != token
    assert session.revoked_at is None


@pytest.mark.parametrize("headers", [{}, {HEADER: "not-a-real-token"}])
def test_consents_require_valid_session(api_client, headers):
    response = api_client.get("/api/v1/consents", headers=headers)
    assert response.status_code == 401
    assert response.get_json()["error_code"] == "UNAUTHORIZED"


def test_revoked_session_is_rejected(api_client):
    token, _ = create_session(api_client)
    assert api_client.delete("/api/v1/client-sessions/current", headers={HEADER: token}).status_code == 204

    response = api_client.get("/api/v1/consents", headers={HEADER: token})
    assert response.status_code == 401

    session = db.session.scalar(sa.select(ClientSession))
    assert session.revoked_at is not None


def test_expired_session_is_rejected(api_client):
    # Ràng buộc ck_client_sessions_expiry đòi expires_at > created_at, nên tạo
    # phiên đã hết hạn trực tiếp thay vì lùi expires_at của phiên vừa cấp.
    token = "expired-session-token"
    now = datetime.now(timezone.utc)
    session = ClientSession(
        token_hash=hash_token(token),
        created_at=now - timedelta(hours=2),
        expires_at=now - timedelta(hours=1),
    )
    db.session.add(session)
    db.session.commit()

    assert api_client.get("/api/v1/consents", headers={HEADER: token}).status_code == 401


def test_consents_start_empty(api_client):
    token, _ = create_session(api_client)
    response = api_client.get("/api/v1/consents", headers={HEADER: token})
    assert response.status_code == 200
    assert response.get_json() == []


def test_grant_consent_with_selected_courses(api_client):
    token, _ = create_session(api_client)
    payload = grant_payload(
        scope={"type": "SELECTED_COURSES", "course_ids": ["INT3306", "INT2204"]}
    )

    put = api_client.put("/api/v1/consents", json=payload, headers={HEADER: token})
    assert put.status_code == 200
    body = put.get_json()
    assert body["data_category"] == "COURSE_DOCUMENTS"
    assert body["purpose"] == "KNOWLEDGE_QA"
    assert body["is_granted"] is True
    assert body["scope"] == {"type": "SELECTED_COURSES", "course_ids": ["INT2204", "INT3306"]}

    listed = api_client.get("/api/v1/consents", headers={HEADER: token}).get_json()
    assert len(listed) == 1
    assert listed[0]["id"] == body["id"]
    assert listed[0]["scope"]["course_ids"] == ["INT2204", "INT3306"]


def test_update_consent_replaces_scope(api_client):
    token, _ = create_session(api_client)
    api_client.put("/api/v1/consents", json=grant_payload(), headers={HEADER: token})

    response = api_client.put(
        "/api/v1/consents",
        json=grant_payload(scope={"type": "ALL_AUTHORIZED_COURSES", "course_ids": []}),
        headers={HEADER: token},
    )
    assert response.status_code == 200
    assert response.get_json()["scope"] == {"type": "ALL_AUTHORIZED_COURSES", "course_ids": []}

    listed = api_client.get("/api/v1/consents", headers={HEADER: token}).get_json()
    assert len(listed) == 1
    assert listed[0]["scope"]["course_ids"] == []


def test_revoke_consent_keeps_single_record(api_client):
    token, _ = create_session(api_client)
    api_client.put("/api/v1/consents", json=grant_payload(), headers={HEADER: token})

    response = api_client.put(
        "/api/v1/consents",
        json=grant_payload(is_granted=False),
        headers={HEADER: token},
    )
    assert response.status_code == 200
    assert response.get_json()["is_granted"] is False

    listed = api_client.get("/api/v1/consents", headers={HEADER: token}).get_json()
    assert len(listed) == 1
    assert listed[0]["is_granted"] is False


def test_consent_is_isolated_between_sessions(api_client):
    token_a, _ = create_session(api_client)
    token_b, _ = create_session(api_client)

    api_client.put("/api/v1/consents", json=grant_payload(), headers={HEADER: token_a})

    assert api_client.get("/api/v1/consents", headers={HEADER: token_b}).get_json() == []

    api_client.put(
        "/api/v1/consents",
        json=grant_payload(
            data_category="QUIZ_SUBMISSIONS",
            purpose="QUIZ_REVIEW",
            scope={"type": "ALL_AUTHORIZED_COURSES"},
        ),
        headers={HEADER: token_b},
    )

    consents_a = api_client.get("/api/v1/consents", headers={HEADER: token_a}).get_json()
    consents_b = api_client.get("/api/v1/consents", headers={HEADER: token_b}).get_json()
    assert len(consents_a) == 1
    assert len(consents_b) == 1
    assert consents_a[0]["data_category"] == "COURSE_DOCUMENTS"
    assert consents_b[0]["data_category"] == "QUIZ_SUBMISSIONS"


def test_invalid_purpose_for_category_returns_422(api_client):
    token, _ = create_session(api_client)
    response = api_client.put(
        "/api/v1/consents",
        json=grant_payload(data_category="GRADE_BOOK", purpose="DOCUMENT_SUMMARY"),
        headers={HEADER: token},
    )
    assert response.status_code == 422
    assert response.get_json()["error_code"] == "CONSENT_PURPOSE_NOT_ALLOWED"


def test_malformed_body_returns_400(api_client):
    token, _ = create_session(api_client)
    response = api_client.put(
        "/api/v1/consents", json={"data_category": "COURSE_DOCUMENTS"}, headers={HEADER: token}
    )
    assert response.status_code == 400
    assert response.get_json()["error_code"] == "BAD_REQUEST"


def test_unknown_path_uses_common_error_format(api_client):
    response = api_client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    body = response.get_json()
    assert body["error_code"] == "NOT_FOUND"
    assert "message" in body
    assert "details" in body


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_session_response_includes_bearer_jwt(api_client):
    _, body = create_session(api_client)

    assert body["token_type"] == "Bearer"
    assert body["access_token"].count(".") == 2
    # Opaque token vẫn được trả để client cũ tiếp tục dùng.
    assert body["session_token"]


def test_bearer_token_authorizes_requests(api_client):
    _, body = create_session(api_client)

    response = api_client.get("/api/v1/consents", headers=bearer(body["access_token"]))
    assert response.status_code == 200
    assert response.get_json() == []


def test_bearer_token_is_accepted_for_consent_write(api_client):
    _, body = create_session(api_client)
    headers = {**bearer(body["access_token"]), "Content-Type": "application/json"}

    put = api_client.put("/api/v1/consents", json=grant_payload(), headers=headers)
    assert put.status_code == 200
    assert put.get_json()["is_granted"] is True


def test_revoked_session_blocks_still_valid_jwt(api_client):
    _, body = create_session(api_client)
    headers = bearer(body["access_token"])

    assert api_client.get("/api/v1/consents", headers=headers).status_code == 200
    assert api_client.delete(
        "/api/v1/client-sessions/current", headers=bearer(body["access_token"])
    ).status_code == 204

    # JWT còn hạn nhưng phiên đã thu hồi: phải bị chặn.
    assert api_client.get("/api/v1/consents", headers=headers).status_code == 401


def test_expired_session_blocks_jwt(api_client):
    token = "expired-jwt-session-token"
    now = datetime.now(timezone.utc)
    session = ClientSession(
        token_hash=hash_token(token),
        created_at=now - timedelta(hours=2),
        expires_at=now - timedelta(hours=1),
    )
    db.session.add(session)
    db.session.commit()

    from student_assistant.shared import jwt as jwt_module
    from student_assistant.shared.auth import jwt_secret

    access_token = jwt_module.encode(session.id, now + timedelta(minutes=10), jwt_secret())
    assert api_client.get("/api/v1/consents", headers=bearer(access_token)).status_code == 401


def test_forged_jwt_is_rejected(api_client):
    _, body = create_session(api_client)
    header, payload, _ = body["access_token"].split(".")
    forged = f"{header}.{payload}.deadbeef"
    assert api_client.get("/api/v1/consents", headers=bearer(forged)).status_code == 401


def test_conflicting_bearer_and_opaque_headers_return_400(api_client):
    _, body = create_session(api_client)
    response = api_client.get(
        "/api/v1/consents",
        headers={
            "Authorization": f"Bearer {body['access_token']}",
            "X-Session-Token": "a-different-token",
        },
    )
    assert response.status_code == 400
    assert response.get_json()["details"] == {"error": "AMBIGUOUS_SESSION_TOKEN"}


def test_opaque_token_still_works_alongside_bearer(api_client):
    _, body = create_session(api_client)
    response = api_client.get("/api/v1/consents", headers={HEADER: body["session_token"]})
    assert response.status_code == 200
    assert response.get_json() == []


def test_refresh_endpoint_issues_new_bearer_jwt_and_respects_revocation(api_client):
    session_token, body = create_session(api_client)
    refreshed = api_client.post("/api/v1/client-sessions/current/token", headers={HEADER: session_token})
    assert refreshed.status_code == 200
    refreshed_body = refreshed.get_json()
    assert refreshed_body["client_session_id"] == body["client_session_id"]
    assert refreshed_body["token_type"] == "Bearer"
    assert refreshed_body["access_token"].count(".") == 2

    assert api_client.get("/api/v1/consents", headers=bearer(refreshed_body["access_token"])).status_code == 200
    assert api_client.delete("/api/v1/client-sessions/current", headers={HEADER: session_token}).status_code == 204
    assert api_client.post("/api/v1/client-sessions/current/token", headers={HEADER: session_token}).status_code == 401
