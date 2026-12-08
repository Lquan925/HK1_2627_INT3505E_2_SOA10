"""Chat integration with real session/consent APIs; only Portal is a test stub."""

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa

from student_assistant import create_app
from student_assistant.extensions import db
from student_assistant.modules.auth.models import ClientSession, ConsentCourse, DataConsent
from student_assistant.modules.chat import repository
from student_assistant.modules.chat.models import ChatCitation, ChatMessage, ChatSession, MessageDocument
from student_assistant.modules.documents.models import Document, DocumentAccess, DocumentChunk
from student_assistant.shared.auth import hash_token


CHAT = "/api/v1/chat/sessions"
HEADER = "X-Session-Token"
JWT_SECRET = "test-jwt-secret-key-0123456789abcdef"


class PortalStub:
    """Portal permissions only: application Auth/consent remains real."""

    def __init__(self):
        self.courses = set()
        self.sources = set()

    def can_access_course(self, owner, course):
        return (owner, course) in self.courses

    def can_access_source(self, owner, course, external_id):
        return (owner, course, external_id) in self.sources


@pytest.fixture(params=["sqlite", "postgresql"])
def integrated_app(request, tmp_path, clear_database):
    if request.param == "postgresql":
        app = request.getfixturevalue("postgres_app")
    else:
        app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": sa.URL.create("sqlite", database=str(tmp_path / "auth-chat.sqlite")),
        })
        with app.app_context():
            @sa.event.listens_for(db.engine, "connect")
            def sqlite_functions(conn, _record):
                conn.create_function("btrim", 1, lambda value: value.strip() if value is not None else None)
                conn.execute("PRAGMA foreign_keys=ON")

            db.metadata.create_all(db.engine, tables=[model.__table__ for model in (
                ClientSession, DataConsent, ConsentCourse, Document, DocumentAccess,
                DocumentChunk, ChatSession, ChatMessage, MessageDocument, ChatCitation,
            )])
    app.config.pop("PORTAL_ACCESS", None)
    try:
        yield app
    finally:
        app.config.pop("PORTAL_ACCESS", None)
        with app.app_context():
            db.session.remove()
            if request.param == "postgresql":
                clear_database()
            else:
                db.engine.dispose()


def new_owner(client):
    response = client.post("/api/v1/client-sessions")
    assert response.status_code == 201, response.json
    return response.json["session_token"], UUID(response.json["client_session_id"])


def headers(token):
    return {HEADER: token}


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def new_bearer_owner(app, client):
    app.config["JWT_SECRET"] = JWT_SECRET
    response = client.post("/api/v1/client-sessions")
    assert response.status_code == 201, response.json
    return bearer(response.json["access_token"]), UUID(response.json["client_session_id"])


def new_chat(client, token, **values):
    response = client.post(CHAT, json={"mode": "GENERAL", **values}, headers=headers(token))
    assert response.status_code == 201, response.json
    return response.json


def consent(client, token, *, purpose="KNOWLEDGE_QA", granted=True, courses=None, all_courses=False):
    response = client.put("/api/v1/consents", headers=headers(token), json={
        "data_category": "COURSE_DOCUMENTS", "purpose": purpose, "is_granted": granted,
        "scope": {"type": "ALL_AUTHORIZED_COURSES" if all_courses else "SELECTED_COURSES",
                  "course_ids": [] if all_courses else (courses or ["SOA"])},
    })
    assert response.status_code == 200, response.json
    return response.json


def test_issued_token_creates_chat_and_reads_persisted_history(integrated_app):
    client = integrated_app.test_client()
    token, owner = new_owner(client)
    session = new_chat(client, token)
    with integrated_app.app_context():
        stored = db.session.get(ClientSession, owner)
        assert stored.token_hash == hash_token(token) and stored.token_hash != token
        repository.add_message(owner, UUID(session["id"]), role="USER", content="SOA là gì?")
        db.session.commit()
    listed = client.get(CHAT, headers=headers(token))
    assert listed.status_code == 200 and listed.json == [session]
    history = client.get(f'{CHAT}/{session["id"]}/messages', headers=headers(token))
    assert history.status_code == 200
    assert [message["content"] for message in history.json] == ["SOA là gì?"]
    assert history.json[0]["role"] == "USER"
    assert client.get("/api/v1/consents", headers=headers(token)).json == []


def test_real_tokens_isolate_owners(integrated_app):
    client = integrated_app.test_client()
    token_a, _ = new_owner(client)
    token_b, _ = new_owner(client)
    session_a = new_chat(client, token_a)
    new_chat(client, token_b)
    assert session_a not in client.get(CHAT, headers=headers(token_b)).json
    foreign = client.get(f'{CHAT}/{session_a["id"]}/messages', headers=headers(token_b))
    missing = client.get(f"{CHAT}/{uuid4()}/messages", headers=headers(token_b))
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json == missing.json


def test_revoking_real_token_blocks_all_chat_endpoints(integrated_app):
    client = integrated_app.test_client()
    token, _ = new_owner(client)
    session = new_chat(client, token)
    assert client.delete("/api/v1/client-sessions/current", headers=headers(token)).status_code == 204
    assert client.get(CHAT, headers=headers(token)).status_code == 401
    assert client.get(f'{CHAT}/{session["id"]}/messages', headers=headers(token)).status_code == 401
    assert client.post(CHAT, json={"mode": "GENERAL"}, headers=headers(token)).status_code == 401


def test_expired_real_token_is_rejected(integrated_app):
    client = integrated_app.test_client()
    token, owner = new_owner(client)
    now = datetime.now(timezone.utc)
    with integrated_app.app_context():
        session = db.session.get(ClientSession, owner)
        session.created_at = now - timedelta(days=2)
        session.expires_at = now - timedelta(days=1)
        db.session.commit()
    assert client.get(CHAT, headers=headers(token)).status_code == 401


@pytest.mark.parametrize("token", [None, "", "not-a-real-token", "x" * 4097])
def test_invalid_tokens_are_controlled_401(integrated_app, token):
    response = integrated_app.test_client().get(CHAT, headers={} if token is None else headers(token))
    assert response.status_code == 401
    assert response.json["error_code"] == "INVALID_SESSION"


def test_consent_does_not_replace_missing_portal_verifier(integrated_app):
    client = integrated_app.test_client()
    token, _ = new_owner(client)
    consent(client, token, all_courses=True)
    response = client.post(CHAT, headers=headers(token), json={"mode": "COURSE_CONTEXT", "course_id": "SOA"})
    assert response.status_code == 503
    assert response.json["error_code"] == "SERVICE_UNAVAILABLE"
    # Authentication remains usable without a Portal dependency for GENERAL.
    new_chat(client, token)


def test_portal_course_permission_is_independent_of_consent(integrated_app):
    client = integrated_app.test_client()
    token, owner = new_owner(client)
    portal = PortalStub()
    integrated_app.config["PORTAL_ACCESS"] = portal
    consent(client, token, all_courses=True)
    denied = client.post(CHAT, headers=headers(token), json={"mode": "COURSE_CONTEXT", "course_id": "SOA"})
    assert denied.status_code == 403
    portal.courses.add((owner, "SOA"))
    course = new_chat(client, token, mode="COURSE_CONTEXT", course_id="SOA")
    assert client.get(f'{CHAT}/{course["id"]}/messages', headers=headers(token)).status_code == 200
    portal.courses.clear()
    assert client.get(f'{CHAT}/{course["id"]}/messages', headers=headers(token)).status_code == 403


def source_history(app, client, token, owner):
    portal = PortalStub()
    portal.courses.add((owner, "SOA"))
    app.config["PORTAL_ACCESS"] = portal
    session = new_chat(client, token, mode="COURSE_CONTEXT", course_id="SOA")
    with app.app_context():
        document = Document(client_session_id=owner, course_id="SOA", external_doc_id=uuid4().hex,
                            title="Current title", index_status="PENDING")
        db.session.add(document)
        db.session.flush()
        db.session.add(DocumentAccess(document_id=document.id, access_status="ALLOWED", permission_source="PORTAL_VERIFIER"))
        chunk = DocumentChunk(document_id=document.id, index_generation=uuid4(), chunk_index=0,
                              content="SOA gồm các dịch vụ.", embedding=[1, 0], embedding_model="test-model")
        db.session.add(chunk)
        db.session.flush()
        message = repository.add_message(owner, UUID(session["id"]), role="ASSISTANT", content="SOA gồm các dịch vụ.",
                                         answer_status="ANSWERED")
        db.session.add(MessageDocument(message_id=message.id, document_id=document.id, used_purpose="KNOWLEDGE_QA"))
        db.session.flush()
        db.session.add(ChatCitation(message_id=message.id, chunk_id=chunk.id, quoted_snippet="các dịch vụ",
                                    document_title_snapshot="Original title", location_label="Slide 1"))
        portal.sources.add((owner, "SOA", document.external_doc_id))
        db.session.commit()
    return f'{CHAT}/{session["id"]}/messages', portal


def test_history_uses_exact_purpose_and_actual_consent_revocation(integrated_app):
    client = integrated_app.test_client()
    token, owner = new_owner(client)
    path, _ = source_history(integrated_app, client, token, owner)
    assert client.get(path, headers=headers(token)).status_code == 403
    consent(client, token, purpose="DOCUMENT_SUMMARY")
    assert client.get(path, headers=headers(token)).status_code == 403
    consent(client, token)
    result = client.get(path, headers=headers(token))
    assert result.status_code == 200, result.json
    assert result.json[0]["citations"][0]["document_title"] == "Original title"
    consent(client, token, granted=False)
    assert client.get(path, headers=headers(token)).status_code == 403


def test_history_scope_narrowing_takes_effect_without_auth_override(integrated_app):
    client = integrated_app.test_client()
    token, owner = new_owner(client)
    path, _ = source_history(integrated_app, client, token, owner)
    consent(client, token, all_courses=True)
    assert client.get(path, headers=headers(token)).status_code == 200
    consent(client, token, courses=["OTHER"])
    assert client.get(path, headers=headers(token)).status_code == 403
    consent(client, token, courses=["SOA"])
    assert client.get(path, headers=headers(token)).status_code == 200


def test_all_course_consent_and_allowed_record_do_not_bypass_portal_source(integrated_app):
    client = integrated_app.test_client()
    token, owner = new_owner(client)
    path, portal = source_history(integrated_app, client, token, owner)
    consent(client, token, all_courses=True)
    assert client.get(path, headers=headers(token)).status_code == 200
    portal.sources.clear()
    assert client.get(path, headers=headers(token)).status_code == 403


def test_another_owners_consent_cannot_unlock_history(integrated_app):
    client = integrated_app.test_client()
    token, owner = new_owner(client)
    other_token, _ = new_owner(client)
    path, _ = source_history(integrated_app, client, token, owner)
    consent(client, other_token, all_courses=True)
    assert client.get(path, headers=headers(token)).status_code == 403


def test_bearer_jwt_authorizes_chat_and_persisted_history(integrated_app):
    client = integrated_app.test_client()
    auth, owner = new_bearer_owner(integrated_app, client)
    created = client.post(CHAT, json={"mode": "GENERAL"}, headers=auth)
    assert created.status_code == 201, created.json
    listed = client.get(CHAT, headers=auth)
    assert listed.status_code == 200 and listed.json == [created.json]
    history = client.get(f'{CHAT}/{created.json["id"]}/messages', headers=auth)
    assert history.status_code == 200 and history.json == []
    with integrated_app.app_context():
        assert db.session.get(ClientSession, owner) is not None


def test_revoked_session_blocks_still_valid_bearer_jwt(integrated_app):
    client = integrated_app.test_client()
    auth, _ = new_bearer_owner(integrated_app, client)
    assert client.get(CHAT, headers=auth).status_code == 200
    assert client.delete("/api/v1/client-sessions/current", headers=auth).status_code == 204
    assert client.get(CHAT, headers=auth).status_code == 401


def test_forged_bearer_jwt_is_rejected_by_chat(integrated_app):
    client = integrated_app.test_client()
    auth, _ = new_bearer_owner(integrated_app, client)
    header, payload, _ = auth["Authorization"].removeprefix("Bearer ").split(".")
    assert client.get(CHAT, headers=bearer(f"{header}.{payload}.deadbeef")).status_code == 401


def test_conflicting_bearer_and_opaque_headers_return_400_for_chat(integrated_app):
    client = integrated_app.test_client()
    auth, _ = new_bearer_owner(integrated_app, client)
    response = client.get(CHAT, headers={**auth, HEADER: "a-different-token"})
    assert response.status_code == 400
    assert response.json["details"] == {"error": "AMBIGUOUS_SESSION_TOKEN"}
