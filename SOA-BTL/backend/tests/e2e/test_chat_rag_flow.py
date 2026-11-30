"""Integration tests for Chat GENERAL and COURSE_CONTEXT RAG flows (UC03)."""

from __future__ import annotations

from uuid import UUID

import sqlalchemy as sa

from student_assistant.extensions import db
from student_assistant.modules.chat.models import ChatMessage


def test_general_chat_session_and_message_history(client, e2e_app, seed_data, auth_headers):
    headers_a = auth_headers(seed_data["session_a"]["token"])

    create_resp = client.post(
        "/api/v1/chat/sessions",
        headers=headers_a,
        json={"mode": "GENERAL"},
    )
    assert create_resp.status_code == 201
    session_data = create_resp.get_json()
    assert session_data["mode"] == "GENERAL"
    assert session_data["course_id"] is None
    chat_session_id = session_data["id"]

    msg_resp = client.post(
        f"/api/v1/chat/sessions/{chat_session_id}/messages",
        headers=headers_a,
        json={"content": "Giải thích ngắn gọn khái niệm microservice?"},
    )
    assert msg_resp.status_code == 200
    assistant_msg = msg_resp.get_json()
    assert assistant_msg["role"] == "ASSISTANT"
    assert assistant_msg["message_type"] == "CHAT"
    assert assistant_msg["citations"] == []

    history_resp = client.get(
        f"/api/v1/chat/sessions/{chat_session_id}/messages",
        headers=headers_a,
    )
    assert history_resp.status_code == 200
    history = history_resp.get_json()
    assert len(history) >= 2
    assert history[0]["role"] == "USER"
    assert history[0]["answer_status"] is None
    assert history[-1]["role"] == "ASSISTANT"

    with e2e_app.app_context():
        count = db.session.scalar(
            sa.select(sa.func.count())
            .select_from(ChatMessage)
            .where(ChatMessage.chat_session_id == UUID(chat_session_id))
        )
        assert count >= 2


def test_course_context_rag_returns_citations_and_persists_history(client, seed_data, auth_headers):
    headers_a = auth_headers(seed_data["session_a"]["token"])
    int3306_doc_id = seed_data["documents"]["INT3306"]["document_id"]

    create_resp = client.post(
        "/api/v1/chat/sessions",
        headers=headers_a,
        json={
            "mode": "COURSE_CONTEXT",
            "course_id": "INT3306",
            "course_name": "Kiến trúc hướng dịch vụ",
        },
    )
    assert create_resp.status_code == 201
    chat_session_id = create_resp.get_json()["id"]

    rag_resp = client.post(
        f"/api/v1/chat/sessions/{chat_session_id}/messages",
        headers=headers_a,
        json={
            "content": "Kiến trúc hướng dịch vụ (SOA) tổ chức phần mềm như thế nào?",
            "document_ids": [int3306_doc_id],
        },
    )
    assert rag_resp.status_code == 200
    rag_msg = rag_resp.get_json()
    assert rag_msg["role"] == "ASSISTANT"
    assert rag_msg["answer_status"] == "ANSWERED"
    assert len(rag_msg["citations"]) >= 1
    assert rag_msg["citations"][0]["document_id"] == int3306_doc_id

    history_resp = client.get(
        f"/api/v1/chat/sessions/{chat_session_id}/messages",
        headers=headers_a,
    )
    assert history_resp.status_code == 200
    messages = history_resp.get_json()
    assistant_msgs = [m for m in messages if m["role"] == "ASSISTANT"]
    assert assistant_msgs
    assert len(assistant_msgs[-1]["citations"]) >= 1


def test_out_of_scope_question_marks_insufficient_context_or_external_knowledge(client, seed_data, auth_headers):
    headers_a = auth_headers(seed_data["session_a"]["token"])
    int3306_doc_id = seed_data["documents"]["INT3306"]["document_id"]

    create_resp = client.post(
        "/api/v1/chat/sessions",
        headers=headers_a,
        json={"mode": "COURSE_CONTEXT", "course_id": "INT3306"},
    )
    assert create_resp.status_code == 201
    chat_session_id = create_resp.get_json()["id"]

    resp = client.post(
        f"/api/v1/chat/sessions/{chat_session_id}/messages",
        headers=headers_a,
        json={
            "content": "Công thức nấu phở bò Hà Nội truyền thống gồm những nguyên liệu gì?",
            "document_ids": [int3306_doc_id],
        },
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert (
        body["answer_status"] == "INSUFFICIENT_CONTEXT"
        or (body["has_external_knowledge"] is True and bool(body["external_knowledge_note"]))
    )
