"""Default Documents adapters with real token, consent and SQL persistence.

Only provider clients and Portal rights are doubled. SQLite supplies the SQL
functions/vector math it lacks; configured PostgreSQL runs real pgvector too.
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID

import pytest
import sqlalchemy as sa

from test_chat_auth import integrated_app, new_owner, new_chat, consent, PortalStub  # noqa: F401
from test_chat_rag import GroundedAI, install_vector_math
from student_assistant import create_app
from student_assistant.extensions import db
from student_assistant.integrations.embeddings import EmbeddingError
from student_assistant.modules.auth.models import ClientSession
from student_assistant.modules.chat import dependencies as chat_dependencies
from student_assistant.modules.chat.models import ChatCitation, ChatMessage
from student_assistant.modules.documents import repository
from student_assistant.modules.documents.errors import DocumentError
from student_assistant.modules.documents.models import Document, DocumentAccess, DocumentChunk


DOCS = "/api/v1/documents"
PAYLOAD = {
    "course_id": "SOA", "external_doc_id": "lecture-1", "title": "Bài giảng SOA",
    "purpose": "KNOWLEDGE_QA", "source_revision": "v1",
    "sections": [{"text": "SOA tổ chức hệ thống thành các dịch vụ.", "location_label": "Slide 1"}],
}


@pytest.fixture
def document_stack(integrated_app, monkeypatch):
    from student_assistant.modules.documents import ai

    app = integrated_app
    install_vector_math(app, monkeypatch)
    with app.app_context():
        if db.engine.dialect.name == "sqlite":
            db.session.connection().connection.driver_connection.create_function(
                "clock_timestamp", 0, lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f"),
            )
    state = SimpleNamespace(calls=[], closed=0, during=None, error=None)

    class ProviderEmbedding:
        def __init__(self, config):
            assert config is app.config

        def embedding_profile(self):
            return "text-embedding-3-small", 2

        def embed_texts(self, texts, model, dimensions):
            assert not db.session().in_transaction()
            assert (model, dimensions) == ("text-embedding-3-small", 2)
            state.calls.append(list(texts))
            if state.during:
                state.during()
            if state.error:
                raise state.error
            return [[1.0, 0.0] for _ in texts]

        def close(self):
            state.closed += 1

    monkeypatch.setattr(ai, "EmbeddingClient", ProviderEmbedding)
    monkeypatch.setattr(chat_dependencies, "EmbeddingClient", ProviderEmbedding)
    grounded = GroundedAI()
    grounded.close = lambda: None
    monkeypatch.setattr(chat_dependencies, "LLMClient", lambda config: grounded)
    client = app.test_client()
    token, owner = new_owner(client)
    portal = app.config["PORTAL_ACCESS"] = PortalStub()
    portal.courses.add((owner, "SOA"))
    portal.sources.add((owner, "SOA", "lecture-1"))
    consent(client, token)
    assert app.config["DOCUMENT_AUTH"].__class__.__name__ == "DocumentAuthAdapter"
    assert app.config["DOCUMENT_AI"].__class__.__name__ == "DocumentAIAdapter"
    return SimpleNamespace(app=app, client=client, token=token, owner=owner, portal=portal,
                           state=state, grounded=grounded, headers={"X-Session-Token": token})


def sync(stack, **changes):
    return stack.client.post(DOCS + "/sync", json={**PAYLOAD, **changes}, headers=stack.headers)


def counts(app):
    with app.app_context():
        return tuple(db.session.scalar(sa.select(sa.func.count()).select_from(model))
                     for model in (Document, DocumentChunk, DocumentAccess))


def test_real_session_consent_sync_and_course_rag_use_default_adapters(document_stack):
    stack = document_stack
    response = sync(stack)
    assert response.status_code == 201, response.json
    assert response.json["index_status"] == "INDEXED"
    document_id = response.json["id"]
    assert counts(stack.app) == (1, 1, 1)
    listed = stack.client.get(DOCS, headers=stack.headers)
    assert listed.status_code == 200 and listed.json[0]["id"] == document_id
    chat = new_chat(stack.client, stack.token, mode="COURSE_CONTEXT", course_id="SOA")
    path = f'/api/v1/chat/sessions/{chat["id"]}/messages'
    answer = stack.client.post(path, json={"content": "SOA là gì?", "document_ids": [document_id]},
                               headers=stack.headers)
    assert answer.status_code == 200, answer.json
    citation, = answer.json["citations"]
    assert citation["document_id"] == document_id
    assert citation["document_title"] == PAYLOAD["title"] and citation["location_label"] == "Slide 1"
    assert len(stack.state.calls) == 2  # document text + question, same provider profile
    assert stack.client.get(path, headers=stack.headers).json[-1] == answer.json


def test_identical_sync_is_idempotent_and_skips_embedding(document_stack):
    stack = document_stack
    first = sync(stack)
    second = sync(stack)
    assert first.status_code == 201 and second.status_code == 200, second.json
    assert first.json["id"] == second.json["id"]
    assert len(stack.state.calls) == 1
    assert counts(stack.app) == (1, 1, 1)


def test_reindex_keeps_old_cited_chunks_and_citation_snapshots(document_stack):
    stack = document_stack
    response = sync(stack)
    assert response.status_code == 201, response.json
    document_id = response.json["id"]
    chat = new_chat(stack.client, stack.token, mode="COURSE_CONTEXT", course_id="SOA")
    path = f'/api/v1/chat/sessions/{chat["id"]}/messages'
    answer = stack.client.post(path, json={"content": "SOA là gì?", "document_ids": [document_id]},
                               headers=stack.headers)
    assert answer.status_code == 200, answer.json
    with stack.app.app_context():
        original = db.session.get(Document, UUID(document_id)).active_index_generation
    updated = sync(stack, title="Tên tài liệu mới", source_revision="v2",
                   sections=[{"text": "SOA hỗ trợ tổ chức ứng dụng thành các dịch vụ độc lập.", "location_label": "Slide 2"}])
    assert updated.status_code == 200 and updated.json["id"] == document_id, updated.json
    with stack.app.app_context():
        assert db.session.get(Document, UUID(document_id)).active_index_generation != original
        assert db.session.get(DocumentChunk, UUID(answer.json["citations"][0]["chunk_id"])) is not None
    assert counts(stack.app) == (1, 2, 1)
    assert stack.client.get(path, headers=stack.headers).json[-1] == answer.json


@pytest.mark.parametrize("token", [None, "", "invalid-token"])
def test_missing_or_invalid_document_token_is_401(document_stack, token):
    stack = document_stack
    response = stack.client.post(DOCS + "/sync", json=PAYLOAD,
                                 headers={} if token is None else {"X-Session-Token": token})
    assert response.status_code == 401 and response.json["error_code"] == "INVALID_SESSION"
    assert stack.state.calls == [] and counts(stack.app) == (0, 0, 0)


@pytest.mark.parametrize("missing", ["consent", "purpose", "course-scope", "portal", "portal-course", "portal-source"])
def test_missing_rights_never_call_embedding(document_stack, missing):
    stack = document_stack
    if missing == "consent":
        consent(stack.client, stack.token, granted=False)
    elif missing == "purpose":
        consent(stack.client, stack.token, granted=False)
        consent(stack.client, stack.token, purpose="DOCUMENT_SUMMARY")
    elif missing == "course-scope":
        consent(stack.client, stack.token, courses=["DB"])
    elif missing == "portal":
        stack.app.config.pop("PORTAL_ACCESS")
    elif missing == "portal-course":
        stack.portal.courses.clear()
    else:
        stack.portal.sources.clear()
    response = sync(stack)
    assert response.status_code == (503 if missing == "portal" else 403), response.json
    assert stack.state.calls == [] and counts(stack.app) == (0, 0, 0)


def test_owner_cannot_list_another_owners_document(document_stack):
    stack = document_stack
    assert sync(stack).status_code == 201
    token_b, _owner_b = new_owner(stack.client)
    consent(stack.client, token_b, all_courses=True)
    response = stack.client.get(DOCS, headers={"X-Session-Token": token_b})
    assert response.status_code == 200 and response.json == []


def test_provider_failure_returns_safe_error_without_rows(document_stack):
    stack = document_stack
    stack.state.error = EmbeddingError(504, "EMBEDDING_TIMEOUT", "Dịch vụ phản hồi quá thời gian.")
    response = sync(stack)
    assert response.status_code == 504 and response.json["error_code"] == "EMBEDDING_TIMEOUT"
    assert counts(stack.app) == (0, 0, 0)
    assert stack.state.closed >= 2  # profile and failed embed calls both closed


@pytest.mark.parametrize("mutation", ["consent", "revoked-token", "expired-token", "source"])
def test_rights_changed_during_embedding_prevent_persistence(document_stack, mutation):
    stack = document_stack

    def change_rights():
        if mutation == "consent":
            # Real consent API writes current state; no fake Auth adapter.
            consent(stack.client, stack.token, granted=False)
        elif mutation == "source":
            stack.portal.sources.clear()
        else:
            owner = db.session.get(ClientSession, stack.owner)
            if mutation == "revoked-token":
                owner.revoked_at = datetime.now(timezone.utc)
            else:
                owner.created_at = datetime.now(timezone.utc) - timedelta(days=2)
                owner.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            db.session.commit()

    stack.state.during = change_rights
    response = sync(stack)
    assert response.status_code == (401 if "token" in mutation else 403), response.json
    assert counts(stack.app) == (0, 0, 0)


def test_document_error_rolls_back_sql_inserts_before_app_context_ends(document_stack, monkeypatch):
    stack = document_stack

    def fail_after_inserts(document_id):
        # sync has inserted a document and queued its chunks at this point.
        db.session.flush()
        assert db.session.scalar(sa.select(sa.func.count()).select_from(Document)) == 1
        raise DocumentError(409, "SIMULATED_CONFLICT", "Tài liệu vừa thay đổi.")

    monkeypatch.setattr(repository, "mark_source_checked", fail_after_inserts)
    with stack.app.app_context():
        response = sync(stack)
        assert response.status_code == 409, response.json
        assert db.session.scalar(sa.select(sa.func.count()).select_from(Document)) == 0
        assert db.session.scalar(sa.select(sa.func.count()).select_from(DocumentChunk)) == 0


@pytest.mark.parametrize("disabled", [False, True])
def test_factory_preserves_explicit_adapters_and_can_start_without_ai_config(disabled):
    auth_adapter, ai_adapter = (None, None) if disabled else (object(), object())
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://",
                      "DOCUMENT_AUTH": auth_adapter, "DOCUMENT_AI": ai_adapter,
                      "LLM_API_KEY": "", "EMBEDDING_API_KEY": ""})
    assert app.config["DOCUMENT_AUTH"] is auth_adapter and app.config["DOCUMENT_AI"] is ai_adapter
    assert app.config.get("PORTAL_ACCESS") is None


@pytest.mark.parametrize("state", ["expired", "revoked"])
def test_default_document_auth_rejects_inactive_tokens(document_stack, state):
    stack = document_stack
    with stack.app.app_context():
        owner = db.session.get(ClientSession, stack.owner)
        if state == "expired":
            owner.created_at = datetime.now(timezone.utc) - timedelta(days=2)
            owner.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        else:
            owner.revoked_at = datetime.now(timezone.utc)
        db.session.commit()
    response = stack.client.get(DOCS, headers=stack.headers)
    assert response.status_code == 401 and response.json["error_code"] == "INVALID_SESSION"
    assert stack.state.calls == []


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def owner_jwt(stack):
    from student_assistant.shared import jwt as jwt_module

    stack.app.config["JWT_SECRET"] = "test-jwt-secret-key-0123456789abcdef"
    return jwt_module.encode(
        stack.owner, datetime.now(timezone.utc) + timedelta(minutes=10), stack.app.config["JWT_SECRET"]
    )


def test_bearer_jwt_authorizes_documents_when_session_is_valid(document_stack):
    stack = document_stack
    auth = bearer(owner_jwt(stack))
    response = stack.client.post(DOCS + "/sync", json=PAYLOAD, headers=auth)
    assert response.status_code == 201, response.json
    assert response.json["index_status"] == "INDEXED"
    listed = stack.client.get(DOCS, headers=auth)
    assert listed.status_code == 200 and [doc["id"] for doc in listed.json] == [response.json["id"]]


def test_revoked_session_blocks_still_valid_bearer_jwt_for_documents(document_stack):
    stack = document_stack
    auth = bearer(owner_jwt(stack))
    assert stack.client.get(DOCS, headers=auth).status_code == 200
    with stack.app.app_context():
        db.session.get(ClientSession, stack.owner).revoked_at = datetime.now(timezone.utc)
        db.session.commit()
    response = stack.client.get(DOCS, headers=auth)
    assert response.status_code == 401 and response.json["error_code"] == "INVALID_SESSION"
