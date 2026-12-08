"""Integration tests for Documents sync, list, search, chunk detail, and summary (UC02, UC04, UC05)."""

from __future__ import annotations

from uuid import UUID

import sqlalchemy as sa

from student_assistant.extensions import db
from student_assistant.modules.chat.models import ChatCitation, ChatMessage


def test_sync_without_consent_returns_403(client, seed_data, auth_headers):
    headers_b = auth_headers(seed_data["session_b"]["token"])
    response = client.post(
        "/api/v1/documents/sync",
        headers=headers_b,
        json={
            "course_id": "INT3306",
            "external_doc_id": "portal-unconsented-doc",
            "title": "Tài liệu chưa được cấp quyền",
            "purpose": "KNOWLEDGE_SEARCH",
            "raw_text": "Nội dung thử nghiệm không có consent.",
        },
    )
    assert response.status_code == 403
    assert response.get_json()["error_code"] == "DOCUMENT_ACCESS_DENIED"


def test_sync_creates_then_updates_existing_document(client, seed_data, auth_headers):
    headers_a = auth_headers(seed_data["session_a"]["token"])
    payload = {
        "course_id": "INT3306",
        "external_doc_id": "e2e-int3306-rest-notes",
        "title": "Bài giảng RESTful API (E2E)",
        "purpose": "KNOWLEDGE_SEARCH",
        "source_revision": "e2e-rev-1",
        "sections": [
            {
                "text": "RESTful API sử dụng các ràng buộc Stateless và giao tiếp qua HTTP.",
                "location_label": "Slide 1",
            },
            {
                "text": "OpenAPI 3.0 mô tả đường dẫn, schema request và response.",
                "location_label": "Slide 2",
            },
        ],
    }

    create_resp = client.post("/api/v1/documents/sync", headers=headers_a, json=payload)
    assert create_resp.status_code == 201
    created = create_resp.get_json()
    assert created["course_id"] == "INT3306"
    assert created["external_doc_id"] == "e2e-int3306-rest-notes"
    assert created["index_status"] == "INDEXED"

    resync_resp = client.post("/api/v1/documents/sync", headers=headers_a, json=payload)
    assert resync_resp.status_code == 200
    updated = resync_resp.get_json()
    assert updated["id"] == created["id"]
    assert updated["index_status"] == "INDEXED"


def test_list_search_chunk_detail_and_summarize_flow(client, e2e_app, seed_data, auth_headers):
    headers_a = auth_headers(seed_data["session_a"]["token"])
    int3306_doc_id = seed_data["documents"]["INT3306"]["document_id"]
    int3306_chunk_id = seed_data["documents"]["INT3306"]["chunk_ids"][0]

    # 1. List documents filtered by course_id
    list_resp = client.get(
        "/api/v1/documents",
        query_string={"course_id": "INT3306"},
        headers=headers_a,
    )
    assert list_resp.status_code == 200
    docs = list_resp.get_json()
    assert any(item["id"] == int3306_doc_id for item in docs)
    assert all(item["course_id"] == "INT3306" for item in docs)

    # 2. Search within consented document scope
    search_resp = client.get(
        "/api/v1/documents/search",
        query_string={
            "query": "SOA",
            "course_id": "INT3306",
            "document_id": int3306_doc_id,
            "limit": 5,
        },
        headers=headers_a,
    )
    assert search_resp.status_code == 200
    hits = search_resp.get_json()
    assert len(hits) >= 1
    assert hits[0]["document_id"] == int3306_doc_id
    assert hits[0]["course_id"] == "INT3306"
    assert hits[0]["chunk_id"]
    assert hits[0]["relevance_score"] > 0

    # 3. Get chunk detail
    chunk_resp = client.get(
        f"/api/v1/documents/{int3306_doc_id}/chunks/{int3306_chunk_id}",
        headers=headers_a,
    )
    assert chunk_resp.status_code == 200
    chunk_detail = chunk_resp.get_json()
    assert chunk_detail["document_id"] == int3306_doc_id
    assert chunk_detail["chunk_id"] == int3306_chunk_id
    assert "SOA" in chunk_detail["content"]

    # 4. Summarize document and verify ChatMessage + ChatCitation persistence in PostgreSQL
    summarize_resp = client.post(
        "/api/v1/documents/summarize",
        headers=headers_a,
        json={
            "document_id": int3306_doc_id,
            "detail_level": "SHORT",
        },
    )
    assert summarize_resp.status_code == 200
    summary_data = summarize_resp.get_json()
    assert summary_data["summary"]
    assert summary_data["session_id"]
    assert summary_data["message_id"]
    assert summary_data["coverage_note"]
    assert len(summary_data["citations"]) >= 1
    assert summary_data["citations"][0]["document_id"] == int3306_doc_id

    with e2e_app.app_context():
        saved_msg = db.session.scalar(
            sa.select(ChatMessage).where(ChatMessage.id == UUID(summary_data["message_id"]))
        )
        assert saved_msg is not None
        assert saved_msg.message_type == "SUMMARY"
        saved_citations = db.session.scalars(
            sa.select(ChatCitation).where(ChatCitation.message_id == saved_msg.id)
        ).all()
        assert len(saved_citations) >= 1
