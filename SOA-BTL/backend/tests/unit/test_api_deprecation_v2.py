"""Unit tests cho cơ chế API Deprecation (RFC 8594), helper V2 và OpenAPI V2."""

import json
import logging
from urllib.parse import unquote, urldefrag, urljoin, urlsplit

import pytest
import yaml

from student_assistant import create_app
from student_assistant.api.v2 import build_pagination
from student_assistant.logging import AUDIT_LOGGER_NAME
from student_assistant.shared.deprecation import (
    DEFAULT_SUNSET_HTTP_DATE,
    V2_SPEC_URL,
    build_deprecation_headers,
)


@pytest.fixture
def unit_app():
    return create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
            "JWT_SECRET": "unit-test-jwt-secret-key-0123456789abcdef",
            "LOCAL_DEMO_ENABLED": False,
        }
    )


@pytest.mark.parametrize(
    ("limit", "offset", "total", "item_count", "expected_has_more"),
    [
        (50, 0, 0, 0, False),
        (50, 0, 1, 1, False),
        (2, 0, 5, 2, True),
        (2, 2, 5, 2, True),
        (2, 4, 5, 1, False),
        (10, 10, 10, 0, False),
    ],
)
def test_build_pagination_metadata(limit, offset, total, item_count, expected_has_more):
    meta = build_pagination(limit, offset, total, item_count)
    assert meta == {
        "limit": limit,
        "offset": offset,
        "total": total,
        "has_more": expected_has_more,
    }


def test_build_deprecation_headers_follow_rfc_8594():
    headers = build_deprecation_headers("/api/v2/documents")
    assert headers["Deprecation"] == "true"
    assert headers["Sunset"] == DEFAULT_SUNSET_HTTP_DATE
    assert '</api/v2/documents>; rel="successor-version"' in headers["Link"]
    assert f'<{V2_SPEC_URL}>; rel="alternate"' in headers["Link"]
    assert headers["Warning"].startswith('299 - "Deprecated API:')
    assert "/api/v2/documents" in headers["Warning"]


def test_v2_endpoints_reject_legacy_session_token_header(unit_app):
    client = unit_app.test_client()
    for path in (
        "/api/v2/documents",
        "/api/v2/chat/sessions",
        "/api/v2/chat/sessions/11111111-1111-4111-8111-111111111111/messages",
    ):
        response = client.get(path, headers={"X-Session-Token": "opaque-legacy-token-123456"})
        assert response.status_code == 401
        body = response.get_json()
        assert body["error_code"] == "LEGACY_AUTH_NOT_SUPPORTED"
        assert response.headers["WWW-Authenticate"] == "Bearer"


def test_v1_deprecated_endpoint_emits_headers_and_audit_warning(unit_app, caplog):
    client = unit_app.test_client()
    with caplog.at_level(logging.WARNING, logger=AUDIT_LOGGER_NAME):
        response = client.get("/api/v1/documents")

    # Dù bị 401 vì thiếu token, middleware Deprecation vẫn thông báo consumer chuyển sang V2.
    assert response.status_code == 401
    assert response.headers["Deprecation"] == "true"
    assert response.headers["Sunset"] == DEFAULT_SUNSET_HTTP_DATE
    assert '</api/v2/documents>; rel="successor-version"' in response.headers["Link"]
    assert '299 - "Deprecated API:' in response.headers["Warning"]

    events = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == AUDIT_LOGGER_NAME and "api_deprecated_usage" in record.getMessage()
    ]
    assert len(events) == 1
    assert events[0]["event"] == "api_deprecated_usage"
    assert events[0]["path"] == "/api/v1/documents"
    assert events[0]["successor"] == "/api/v2/documents"
    assert events[0]["sunset"] == DEFAULT_SUNSET_HTTP_DATE


def test_non_deprecated_v1_endpoint_has_no_deprecation_headers(unit_app):
    client = unit_app.test_client()
    response = client.get("/api/v1/consents")
    assert response.status_code == 401
    assert "Deprecation" not in response.headers
    assert "Sunset" not in response.headers


def test_swagger_ui_v2_and_openapi_v2_references(unit_app):
    client = unit_app.test_client()

    # Swagger UI V2 phục vụ tại /docs/v2
    docs_v2 = client.get("/docs/v2", follow_redirects=True)
    assert docs_v2.status_code == 200
    html = docs_v2.get_data(as_text=True)
    assert '"/openapi/openapi-v2.yaml"' in html

    # Kiểm tra toàn bộ $ref trong openapi-v2.yaml phân giải hợp lệ
    documents = {}
    pending = []

    def load_document(url):
        if url not in documents:
            resp = client.get(url)
            assert resp.status_code == 200, url
            assert resp.mimetype == "application/yaml"
            documents[url] = yaml.safe_load(resp.data)
            pending.append(url)
        return documents[url]

    def walk(node, document_url):
        if isinstance(node, dict):
            if "$ref" in node:
                ref = node["$ref"]
                if ref.startswith("#/"):
                    target = documents[document_url]
                    for token in unquote(ref[2:]).split("/"):
                        key = token.replace("~1", "/").replace("~0", "~")
                        target = target[int(key)] if isinstance(target, list) else target[key]
                else:
                    target_url, fragment = urldefrag(urljoin(document_url, ref))
                    assert not urlsplit(target_url).netloc
                    assert target_url.startswith("/openapi/")
                    target = load_document(target_url)
                    if fragment:
                        for token in unquote(fragment)[1:].split("/"):
                            key = token.replace("~1", "/").replace("~0", "~")
                            target = target[int(key)] if isinstance(target, list) else target[key]
            for val in node.values():
                walk(val, document_url)
        elif isinstance(node, list):
            for item in node:
                walk(item, document_url)

    v2_root = load_document("/openapi/openapi-v2.yaml")
    visited = set()
    while pending:
        url = pending.pop()
        if url not in visited:
            visited.add(url)
            walk(documents[url], url)

    assert v2_root["openapi"] == "3.0.3"
    assert v2_root["servers"][0]["url"] == "/api/v2"
    assert v2_root["security"] == [{"bearerAuth": []}]
    assert "sessionAuth" not in v2_root["components"]["securitySchemes"]
    assert set(v2_root["paths"]) == {
        "/documents",
        "/chat/sessions",
        "/chat/sessions/{session_id}/messages",
    }

    # Kiểm tra V1 đã đánh dấu deprecated: true trên 3 endpoint tương ứng
    v1_docs = yaml.safe_load(client.get("/openapi/paths/documents.yaml").data)
    v1_chat = yaml.safe_load(client.get("/openapi/paths/chat.yaml").data)
    assert v1_docs["/documents"]["get"]["deprecated"] is True
    assert v1_chat["/chat/sessions"]["get"]["deprecated"] is True
    assert v1_chat["/chat/sessions/{session_id}/messages"]["get"]["deprecated"] is True


def test_v1_and_v2_http_flow_for_documents_and_chat_without_postgres(monkeypatch, caplog):
    """Kiểm chứng đầy đủ luồng HTTP V1 (deprecated) và V2 (pagination envelope + Bearer-only)."""
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from uuid import UUID

    from student_assistant.modules.chat import service as chat_service
    from student_assistant.modules.documents import repository as documents_repository

    owner_id = UUID("11111111-1111-4111-8111-111111111111")
    session_id = "22222222-2222-4222-8222-222222222222"

    class FakeDocAuth:
        def authenticate(self, token):
            return owner_id if token == "valid-bearer-jwt" else None

    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
            "JWT_SECRET": "unit-test-jwt-secret-key-0123456789abcdef",
            "LOCAL_DEMO_ENABLED": False,
            "DOCUMENT_AUTH": FakeDocAuth(),
        }
    )

    sample_docs = [
        SimpleNamespace(
            id=UUID(f"00000000-0000-4000-8000-00000000000{i}"),
            course_id="INT3306",
            external_doc_id=f"doc-{i}",
            title=f"Bài giảng {i}",
            index_status="INDEXED",
            created_at=datetime(2026, 12, 14, 14, i, tzinfo=timezone.utc),
            is_partial_content=False,
            source_url=None,
            source_revision="rev-1",
        )
        for i in (1, 2, 3)
    ]
    sample_sessions = [
        {
            "id": session_id,
            "course_id": "INT3306",
            "course_name": "SOA",
            "mode": "COURSE_CONTEXT",
            "created_at": "2026-12-14T14:00:00+00:00",
        }
    ]
    sample_messages = [
        {
            "id": "33333333-3333-4333-8333-333333333333",
            "role": "USER",
            "content": "REST là gì?",
            "has_external_knowledge": False,
            "external_knowledge_note": None,
            "answer_status": None,
            "message_type": "CHAT",
            "is_partial_content": False,
            "coverage_note": None,
            "citations": [],
            "created_at": "2026-12-14T14:01:00+00:00",
        }
    ]

    monkeypatch.setattr(
        documents_repository,
        "list_documents",
        lambda _owner, _course, limit, offset: sample_docs[offset : offset + limit],
    )
    monkeypatch.setattr(
        documents_repository, "count_documents", lambda _owner, _course: len(sample_docs)
    )
    monkeypatch.setattr(
        chat_service,
        "authenticate",
        lambda token: owner_id if token == "valid-bearer-jwt" else (_ for _ in ()).throw(
            chat_service.invalid_session()
        ),
    )
    monkeypatch.setattr(chat_service, "list_sessions", lambda _owner, _f: sample_sessions)
    monkeypatch.setattr(
        chat_service, "list_sessions_paginated", lambda _owner, _f: (sample_sessions, 3)
    )
    monkeypatch.setattr(chat_service, "list_messages", lambda _o, _sid, _p: sample_messages)
    monkeypatch.setattr(
        chat_service, "list_messages_paginated", lambda _o, _sid, _p: (sample_messages, 1)
    )

    client = app.test_client()
    bearer = {"Authorization": "Bearer valid-bearer-jwt"}

    # 1. Documents V1 vs V2
    with caplog.at_level(logging.WARNING, logger=AUDIT_LOGGER_NAME):
        v1_docs = client.get("/api/v1/documents?limit=2&offset=0", headers=bearer)
    assert v1_docs.status_code == 200
    assert isinstance(v1_docs.get_json(), list)
    assert len(v1_docs.get_json()) == 2
    assert v1_docs.headers["Deprecation"] == "true"
    assert v1_docs.headers["Sunset"] == DEFAULT_SUNSET_HTTP_DATE
    assert '</api/v2/documents>; rel="successor-version"' in v1_docs.headers["Link"]

    v2_docs = client.get("/api/v2/documents?limit=2&offset=0", headers=bearer)
    assert v2_docs.status_code == 200
    assert "Deprecation" not in v2_docs.headers
    assert v2_docs.get_json()["pagination"] == {
        "limit": 2,
        "offset": 0,
        "total": 3,
        "has_more": True,
    }
    assert len(v2_docs.get_json()["items"]) == 2

    # 2. Chat sessions V1 vs V2
    v1_sessions = client.get("/api/v1/chat/sessions?limit=1&offset=0", headers=bearer)
    assert v1_sessions.status_code == 200
    assert isinstance(v1_sessions.get_json(), list)
    assert v1_sessions.headers["Deprecation"] == "true"
    assert '</api/v2/chat/sessions>; rel="successor-version"' in v1_sessions.headers["Link"]

    v2_sessions = client.get("/api/v2/chat/sessions?limit=1&offset=0", headers=bearer)
    assert v2_sessions.status_code == 200
    assert "Deprecation" not in v2_sessions.headers
    assert v2_sessions.get_json()["pagination"] == {
        "limit": 1,
        "offset": 0,
        "total": 3,
        "has_more": True,
    }

    # 3. Chat messages V1 (dynamic Link with session_id) vs V2
    v1_msgs = client.get(f"/api/v1/chat/sessions/{session_id}/messages", headers=bearer)
    assert v1_msgs.status_code == 200
    assert isinstance(v1_msgs.get_json(), list)
    assert v1_msgs.headers["Deprecation"] == "true"
    assert (
        f'</api/v2/chat/sessions/{session_id}/messages>; rel="successor-version"'
        in v1_msgs.headers["Link"]
    )

    v2_msgs = client.get(f"/api/v2/chat/sessions/{session_id}/messages", headers=bearer)
    assert v2_msgs.status_code == 200
    assert "Deprecation" not in v2_msgs.headers
    assert v2_msgs.get_json()["pagination"] == {
        "limit": 50,
        "offset": 0,
        "total": 1,
        "has_more": False,
    }

