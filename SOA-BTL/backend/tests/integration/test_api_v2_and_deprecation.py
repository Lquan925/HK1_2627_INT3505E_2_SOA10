"""Integration tests trên PostgreSQL thật cho API V2 và cơ chế Deprecation V1."""

import json
import logging
from uuid import UUID

from student_assistant.extensions import db
from student_assistant.logging import AUDIT_LOGGER_NAME
from student_assistant.modules.chat.models import ChatMessage, ChatSession
from student_assistant.modules.documents.models import Document
from student_assistant.shared.deprecation import DEFAULT_SUNSET_HTTP_DATE


def _create_session(api_client) -> tuple[UUID, str, str]:
    response = api_client.post("/api/v1/client-sessions")
    assert response.status_code == 201
    body = response.get_json()
    return UUID(body["client_session_id"]), body["session_token"], body["access_token"]


def _grant_documents_consent(api_client, bearer_token: str, course_ids: list[str]) -> None:
    response = api_client.put(
        "/api/v1/consents",
        headers={"Authorization": f"Bearer {bearer_token}"},
        json={
            "data_category": "COURSE_DOCUMENTS",
            "purpose": "KNOWLEDGE_QA",
            "is_granted": True,
            "scope": {"type": "SELECTED_COURSES", "course_ids": course_ids},
        },
    )
    assert response.status_code == 200


def test_documents_v1_deprecated_headers_and_v2_pagination_envelope(api_client, caplog):
    owner_id, opaque_token, access_token = _create_session(api_client)
    other_owner_id, _, _ = _create_session(api_client)
    _grant_documents_consent(api_client, access_token, ["INT3306"])

    db.session.add_all(
        [
            Document(
                client_session_id=owner_id,
                course_id="INT3306",
                external_doc_id=f"doc-{idx}",
                title=f"Tài liệu SOA {idx}",
                index_status="INDEXED",
            )
            for idx in range(1, 4)
        ]
        + [
            # Tài liệu của owner khác không được tính vào total của owner hiện tại
            Document(
                client_session_id=other_owner_id,
                course_id="INT3306",
                external_doc_id="other-doc",
                title="Tài liệu người khác",
                index_status="INDEXED",
            ),
            # Tài liệu môn chưa cấp consent cũng không được tính vào total
            Document(
                client_session_id=owner_id,
                course_id="INT2208",
                external_doc_id="unconsented-doc",
                title="Môn chưa consent",
                index_status="INDEXED",
            ),
        ]
    )
    db.session.commit()

    # 1. V1 vẫn trả mảng JSON (tương thích ngược) nhưng đính kèm đủ header Deprecation + log cảnh báo
    with caplog.at_level(logging.WARNING, logger=AUDIT_LOGGER_NAME):
        v1_resp = api_client.get(
            "/api/v1/documents?course_id=INT3306&limit=2&offset=0",
            headers={"X-Session-Token": opaque_token},
        )
    assert v1_resp.status_code == 200
    assert isinstance(v1_resp.get_json(), list)
    assert len(v1_resp.get_json()) == 2
    assert v1_resp.headers["Deprecation"] == "true"
    assert v1_resp.headers["Sunset"] == DEFAULT_SUNSET_HTTP_DATE
    assert '</api/v2/documents>; rel="successor-version"' in v1_resp.headers["Link"]
    assert '299 - "Deprecated API:' in v1_resp.headers["Warning"]

    dep_logs = [
        json.loads(r.getMessage())
        for r in caplog.records
        if r.name == AUDIT_LOGGER_NAME and "api_deprecated_usage" in r.getMessage()
    ]
    assert dep_logs
    assert dep_logs[-1]["successor"] == "/api/v2/documents"
    assert opaque_token not in caplog.text

    # 2. V2 từ chối legacy X-Session-Token
    v2_legacy = api_client.get(
        "/api/v2/documents?course_id=INT3306",
        headers={"X-Session-Token": opaque_token},
    )
    assert v2_legacy.status_code == 401
    assert v2_legacy.get_json()["error_code"] == "LEGACY_AUTH_NOT_SUPPORTED"

    # 3. V2 chấp nhận Bearer JWT và trả về pagination envelope chính xác
    page1 = api_client.get(
        "/api/v2/documents?course_id=INT3306&limit=2&offset=0",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert page1.status_code == 200
    assert "Deprecation" not in page1.headers
    body1 = page1.get_json()
    assert len(body1["items"]) == 2
    assert body1["pagination"] == {"limit": 2, "offset": 0, "total": 3, "has_more": True}

    page2 = api_client.get(
        "/api/v2/documents?course_id=INT3306&limit=2&offset=2",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert page2.status_code == 200
    body2 = page2.get_json()
    assert len(body2["items"]) == 1
    assert body2["pagination"] == {"limit": 2, "offset": 2, "total": 3, "has_more": False}


def test_chat_sessions_and_messages_v1_deprecated_and_v2_envelope(api_client):
    owner_id, opaque_token, access_token = _create_session(api_client)
    bearer = {"Authorization": f"Bearer {access_token}"}

    # Tạo 3 phiên chat GENERAL
    sessions = [
        ChatSession(client_session_id=owner_id, mode="GENERAL")
        for _ in range(3)
    ]
    db.session.add_all(sessions)
    db.session.flush()
    target_session = sessions[0]

    db.session.add_all(
        [
            ChatMessage(
                chat_session_id=target_session.id,
                role="USER",
                content=f"Câu hỏi {idx}",
                message_type="CHAT",
            )
            for idx in range(1, 4)
        ]
    )
    db.session.commit()

    # V1 /chat/sessions trả mảng + Deprecation headers
    v1_sessions = api_client.get("/api/v1/chat/sessions?limit=2&offset=0", headers=bearer)
    assert v1_sessions.status_code == 200
    assert isinstance(v1_sessions.get_json(), list)
    assert v1_sessions.headers["Deprecation"] == "true"
    assert '</api/v2/chat/sessions>; rel="successor-version"' in v1_sessions.headers["Link"]

    # V2 /chat/sessions trả pagination envelope
    v2_sessions = api_client.get("/api/v2/chat/sessions?limit=2&offset=0", headers=bearer)
    assert v2_sessions.status_code == 200
    assert "Deprecation" not in v2_sessions.headers
    s_body = v2_sessions.get_json()
    assert len(s_body["items"]) == 2
    assert s_body["pagination"] == {"limit": 2, "offset": 0, "total": 3, "has_more": True}

    # V1 /chat/sessions/{id}/messages có Link dynamic thay đúng session_id
    sid = str(target_session.id)
    v1_msgs = api_client.get(f"/api/v1/chat/sessions/{sid}/messages?limit=2&offset=0", headers=bearer)
    assert v1_msgs.status_code == 200
    assert isinstance(v1_msgs.get_json(), list)
    assert v1_msgs.headers["Deprecation"] == "true"
    assert f'</api/v2/chat/sessions/{sid}/messages>; rel="successor-version"' in v1_msgs.headers["Link"]

    # V2 /chat/sessions/{id}/messages trả pagination envelope & từ chối X-Session-Token
    v2_msgs_legacy = api_client.get(
        f"/api/v2/chat/sessions/{sid}/messages",
        headers={"X-Session-Token": opaque_token},
    )
    assert v2_msgs_legacy.status_code == 401
    assert v2_msgs_legacy.get_json()["error_code"] == "LEGACY_AUTH_NOT_SUPPORTED"

    v2_msgs = api_client.get(f"/api/v2/chat/sessions/{sid}/messages?limit=2&offset=0", headers=bearer)
    assert v2_msgs.status_code == 200
    assert "Deprecation" not in v2_msgs.headers
    m_body = v2_msgs.get_json()
    assert len(m_body["items"]) == 2
    assert m_body["pagination"] == {"limit": 2, "offset": 0, "total": 3, "has_more": True}

    v2_msgs_last = api_client.get(f"/api/v2/chat/sessions/{sid}/messages?limit=2&offset=2", headers=bearer)
    assert v2_msgs_last.status_code == 200
    m_last = v2_msgs_last.get_json()
    assert len(m_last["items"]) == 1
    assert m_last["pagination"] == {"limit": 2, "offset": 2, "total": 3, "has_more": False}
