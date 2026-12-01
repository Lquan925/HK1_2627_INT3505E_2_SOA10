"""RAG uses real SQL storage; provider calls and SQLite vector math are doubled.

With TEST_DATABASE_URL, the same cases also exercise real pgvector and triggers.
"""

import json
from math import sqrt
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa

from test_chat import ROOT, chat_app, create, headers  # noqa: F401
from test_chat_auth import integrated_app, new_owner, new_chat, consent, PortalStub  # noqa: F401
from student_assistant.extensions import db
from student_assistant.integrations.embeddings import EmbeddingError
from student_assistant.integrations.llm import LLMError
from student_assistant.modules.chat import repository, rag
from student_assistant.modules.chat.models import ChatMessage, MessageDocument, ChatCitation
from student_assistant.modules.documents import vector_repository
from student_assistant.modules.documents.models import Document, DocumentAccess, DocumentChunk


class EmbeddingStub:
    def __init__(self, during=None):
        self.calls = []
        self.during = during

    def embedding_profile(self):
        return "test-model", 2

    def embed_texts(self, texts, model, dimensions):
        assert not db.session().in_transaction()
        self.calls.append((texts, model, dimensions))
        if self.during:
            self.during()
        return [[1.0, 0.0]]


class GroundedAI:
    def __init__(self, during=None, change=None):
        self.calls = []
        self.during = during
        self.change = change or {}

    def answer_question(self, question, excerpts, *, history, mode):
        assert not db.session().in_transaction()
        self.calls.append((question, excerpts, history, mode))
        if self.during:
            self.during()
        return {"content": "SOA tổ chức hệ thống theo các dịch vụ.", "answer_status": "ANSWERED",
                "has_external_knowledge": False, "external_knowledge_note": None,
                "citations": [{"chunk_id": excerpts[0]["chunk_id"], "quote": excerpts[0]["text"][:20]}],
                **self.change}


def install_vector_math(app, monkeypatch):
    with app.app_context():
        if db.engine.dialect.name != "sqlite":
            return
        # SQLite has no pgvector. SQL permission/generation filtering stays real.
        db.session.connection().connection.driver_connection.create_function(
            "vector_dims", 1, lambda value: len(json.loads(value)),
        )

    def sqlite_search(owner, purpose, ids, course, model, embedding, limit, query=None, *, document_scope=None):
        scope = document_scope.subquery()
        rows = db.session.execute(sa.select(
            DocumentChunk, scope.c.title, scope.c.course_id, scope.c.source_url,
        ).join(scope, sa.and_(DocumentChunk.document_id == scope.c.id,
                             DocumentChunk.index_generation == scope.c.active_index_generation)).where(
            scope.c.index_status == "INDEXED", DocumentChunk.embedding_model == model,
            sa.func.vector_dims(DocumentChunk.embedding) == len(embedding),
        )).all()
        ranked = []
        for row in rows:
            vector = row[0].embedding
            score = sum(float(a) * b for a, b in zip(vector, embedding)) / (
                sqrt(sum(float(a) ** 2 for a in vector)) * sqrt(sum(b ** 2 for b in embedding)))
            if score > 0:
                ranked.append((*row, score))
        return sorted(ranked, key=lambda row: (-row[-1], str(row[0].id)))[:limit]

    monkeypatch.setattr(vector_repository, "search_chunks", sqlite_search)


@pytest.fixture
def rag_setup(chat_app, monkeypatch):
    install_vector_math(chat_app, monkeypatch)
    client = chat_app.test_client()
    session = create(client, "COURSE_CONTEXT", course_id="SOA")
    owner = chat_app.config["CHAT_AUTH"].tokens["token-a"]
    ids = add_documents(chat_app, owner)
    chat_app.config["CHAT_EMBEDDING"] = EmbeddingStub()
    chat_app.config["CHAT_AI"] = GroundedAI()
    return chat_app, client, f'{ROOT}/{session["id"]}/messages', UUID(session["id"]), owner, ids


def add_documents(app, owner, count=2):
    ids = []
    with app.app_context():
        for index in range(count):
            generation = uuid4()
            document = Document(client_session_id=owner, course_id="SOA", external_doc_id=uuid4().hex,
                                title=f"Bài giảng {index}", source_revision="v1", index_status="INDEXED",
                                active_index_generation=generation)
            db.session.add(document)
            db.session.flush()
            db.session.add(DocumentAccess(document_id=document.id, access_status="ALLOWED", permission_source="TEST"))
            db.session.add(DocumentChunk(document_id=document.id, index_generation=generation, source_revision="v1",
                                         chunk_index=0, content=f"SOA gồm các dịch vụ. Nội dung {index}.",
                                         location_label=f"Slide {index}", embedding=[1, index * 0.2],
                                         embedding_model="test-model"))
            ids.append(document.id)
        db.session.commit()
    return ids


def send(client, path, ids, **kwargs):
    return client.post(path, json={"content": "SOA là gì?", "document_ids": [str(key) for key in ids]},
                       headers=kwargs.pop("headers", headers()), **kwargs)


def reindex_document(document):
    """Publish a complete new generation, as a real resync would do."""
    generation = uuid4()
    db.session.add(DocumentChunk(
        document_id=document.id, index_generation=generation, source_revision=document.source_revision,
        chunk_index=0, content="SOA gồm các dịch vụ. Nội dung đã đồng bộ lại.",
        embedding=[1, 0], embedding_model="test-model",
    ))
    document.active_index_generation = generation


def counts(app):
    with app.app_context():
        return tuple(db.session.scalar(sa.select(sa.func.count()).select_from(model))
                     for model in (ChatMessage, MessageDocument, ChatCitation))


def test_rag_persists_full_sources_and_real_citation_and_followup(rag_setup):
    app, client, path, _, owner, ids = rag_setup
    result = send(client, path, ids)
    assert result.status_code == 200, result.json
    assert result.json["answer_status"] == "ANSWERED"
    assert result.json["has_external_knowledge"] is False
    assert result.json["external_knowledge_note"] is None
    citation, = result.json["citations"]
    assert citation["document_id"] == str(ids[0])
    assert citation["document_title"] == "Bài giảng 0" and citation["location_label"] == "Slide 0"
    assert counts(app) == (2, 2, 1)  # Two supplied excerpts, only one cited.
    with app.app_context():
        sources = db.session.scalars(sa.select(MessageDocument)).all()
        assert {item.document_id for item in sources} == set(ids)
        assert all(item.used_purpose == "KNOWLEDGE_QA" and item.source_revision_snapshot == "v1" for item in sources)
        # Live metadata changes must not replace the citation snapshot.
        db.session.get(Document, ids[0]).title = "Tên mới"
        db.session.commit()
    history = client.get(path, headers=headers()).json
    assert [message["role"] for message in history] == ["USER", "ASSISTANT"]
    assert history[-1] == result.json
    assert send(client, path, ids).status_code == 200
    assert [item["role"] for item in app.config["CHAT_AI"].calls[-1][2]] == ["user", "assistant"]
    # A source not cited by AI is still protected on all future history pages.
    with app.app_context():
        external = db.session.get(Document, ids[1]).external_doc_id
    app.config["CHAT_AUTH"].denied_sources.add((owner, "SOA", external))
    assert client.get(path + "?limit=1", headers=headers()).status_code == 403
    assert send(client, path, ids).status_code == 403


@pytest.mark.parametrize("denied", ["other-owner", "wrong-course", "missing", "access", "consent", "source"])
def test_scope_denied_before_any_provider_call(rag_setup, denied):
    app, client, path, _, owner, ids = rag_setup
    with app.app_context():
        doc = db.session.get(Document, ids[0])
        if denied == "other-owner":
            ids = add_documents(app, app.config["CHAT_AUTH"].tokens["token-b"])
        elif denied == "wrong-course":
            # Identity is immutable on PostgreSQL, so create a separate DB-course source.
            doc = Document(client_session_id=owner, course_id="DB", external_doc_id=uuid4().hex, title="DB")
            db.session.add(doc)
            db.session.flush()
            ids = [doc.id]
        elif denied == "missing":
            ids = [uuid4()]
        elif denied == "access":
            db.session.get(DocumentAccess, ids[0]).access_status = "DENIED"
        elif denied == "consent":
            app.config["CHAT_AUTH"].denied_consents.add((owner, "SOA", "KNOWLEDGE_QA"))
        else:
            app.config["CHAT_AUTH"].denied_sources.add((owner, "SOA", doc.external_doc_id))
        db.session.commit()
    response = send(client, path, ids)
    assert response.status_code == 403, response.json
    assert app.config["CHAT_EMBEDDING"].calls == app.config["CHAT_AI"].calls == []
    assert counts(app) == (0, 0, 0)


@pytest.mark.parametrize("state", ["pending", "model", "dimensions", "old-generation"])
def test_requires_current_compatible_index(rag_setup, state):
    app, client, path, _, _, ids = rag_setup
    with app.app_context():
        doc = db.session.get(Document, ids[0])
        if state == "pending":
            doc.index_status = "PENDING"
        elif state == "old-generation":
            # Old chunks may remain during reindexing, but cannot be published
            # as INDEXED without a complete active generation.
            doc.index_status = "PENDING"
            doc.active_index_generation = None
        else:
            # Replace chunks instead of mutating immutable PostgreSQL fields.
            db.session.execute(sa.delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))
            db.session.add(DocumentChunk(document_id=doc.id, index_generation=doc.active_index_generation,
                                         chunk_index=0, content="SOA", embedding_model="other" if state == "model" else "test-model",
                                         embedding=[1, 0, 0] if state == "dimensions" else [1, 0]))
        db.session.commit()
    response = send(client, path, ids)
    assert response.status_code == 422, response.json
    assert response.json["error_code"] == "DOCUMENT_NOT_INDEXED"
    assert app.config["CHAT_EMBEDDING"].calls == []
    assert counts(app) == (0, 0, 0)


def test_no_relevant_chunks_returns_insufficient_without_llm(rag_setup):
    app, client, path, _, _, ids = rag_setup
    app.config["CHAT_EMBEDDING"].embed_texts = lambda *args: [[-1, 0]]
    app.config["CHAT_AI"] = None
    response = send(client, path, ids)
    assert response.status_code == 200, response.json
    assert response.json["answer_status"] == "INSUFFICIENT_CONTEXT"
    assert response.json["citations"] == []
    assert counts(app) == (2, 0, 0)


@pytest.mark.parametrize("change", [
    {"citations": [{"chunk_id": str(uuid4()), "quote": "SOA"}]},
    {"citations": []}, {"citations": [{"chunk_id": "fake", "quote": "invented"}]},
    {"has_external_knowledge": True}, {"external_knowledge_note": "outside"},
    {"answer_status": "OTHER"}, {"content": ""},
])
def test_invalid_grounded_answer_cannot_be_saved(rag_setup, change):
    app, client, path, _, _, ids = rag_setup
    app.config["CHAT_AI"] = GroundedAI(change=change)
    response = send(client, path, ids)
    assert response.status_code == 503, response.json
    assert response.json["error_code"] == "CHAT_ANSWER_INVALID"
    assert counts(app) == (0, 0, 0)


@pytest.mark.parametrize("stage", ["embedding", "llm"])
@pytest.mark.parametrize("mutation", ["source", "consent", "access", "generation", "revision", "token"])
def test_changes_while_awaiting_provider_prevent_saving(rag_setup, stage, mutation):
    app, client, path, _, owner, ids = rag_setup

    def change():
        from datetime import datetime, timezone
        from student_assistant.modules.auth.models import ClientSession
        doc = db.session.get(Document, ids[0])
        if mutation == "source":
            app.config["CHAT_AUTH"].denied_sources.add((owner, "SOA", doc.external_doc_id))
        elif mutation == "consent":
            app.config["CHAT_AUTH"].denied_consents.add((owner, "SOA", "KNOWLEDGE_QA"))
        elif mutation == "access":
            db.session.get(DocumentAccess, ids[0]).access_status = "DENIED"
        elif mutation == "generation":
            reindex_document(doc)
        elif mutation == "revision":
            doc.source_revision = "v2"
        else:
            db.session.get(ClientSession, owner).revoked_at = datetime.now(timezone.utc)
        db.session.commit()

    app.config["CHAT_EMBEDDING" if stage == "embedding" else "CHAT_AI"].during = change
    result = send(client, path, ids)
    expected = 409 if mutation in ("generation", "revision") else 401 if mutation == "token" else 403
    assert result.status_code == expected, result.json
    assert counts(app) == (0, 0, 0)
    if stage == "embedding":
        assert app.config["CHAT_AI"].calls == []


@pytest.mark.parametrize("stage", ["embedding", "llm"])
def test_provider_timeout_rolls_back(rag_setup, stage):
    app, client, path, _, _, ids = rag_setup

    def fail(*args, **kwargs):
        error = EmbeddingError if stage == "embedding" else LLMError
        raise error(504, "PROVIDER_TIMEOUT", "Dịch vụ phản hồi quá thời gian.")

    setattr(app.config["CHAT_EMBEDDING" if stage == "embedding" else "CHAT_AI"],
            "embed_texts" if stage == "embedding" else "answer_question", fail)
    response = send(client, path, ids)
    assert response.status_code == 504 and response.json["error_code"] == "PROVIDER_TIMEOUT"
    assert counts(app) == (0, 0, 0)


def test_source_storage_failure_rolls_back_messages(rag_setup, monkeypatch):
    app, client, path, _, _, ids = rag_setup

    def fail(*args):
        raise RuntimeError("simulated source storage failure")

    monkeypatch.setattr(repository, "add_answer_sources", fail)
    response = send(client, path, ids)
    assert response.status_code == 500
    assert counts(app) == (0, 0, 0)


def test_real_consent_exact_purpose_and_scope_are_required(integrated_app, monkeypatch):
    app = integrated_app
    install_vector_math(app, monkeypatch)
    client = app.test_client()
    token, owner = new_owner(client)
    portal = app.config["PORTAL_ACCESS"] = PortalStub()
    portal.courses.add((owner, "SOA"))
    session = new_chat(client, token, mode="COURSE_CONTEXT", course_id="SOA")
    ids = add_documents(app, owner)
    with app.app_context():
        for document in db.session.scalars(sa.select(Document)).all():
            portal.sources.add((owner, "SOA", document.external_doc_id))
    app.config["CHAT_EMBEDDING"] = EmbeddingStub()
    app.config["CHAT_AI"] = GroundedAI()
    path = f'{ROOT}/{session["id"]}/messages'
    request_headers = {"X-Session-Token": token}
    consent(client, token, purpose="DOCUMENT_SUMMARY")
    assert send(client, path, ids, headers=request_headers).status_code == 403
    consent(client, token, courses=["DB"])
    assert send(client, path, ids, headers=request_headers).status_code == 403
    consent(client, token)
    result = send(client, path, ids, headers=request_headers)
    assert result.status_code == 200, result.json
    consent(client, token, granted=False)
    assert client.get(path, headers=request_headers).status_code == 403
    assert send(client, path, ids, headers=request_headers).status_code == 403


def test_inactive_incompatible_and_unselected_chunks_never_reach_llm(rag_setup):
    app, client, path, _, owner, ids = rag_setup
    add_documents(app, owner, count=1)  # Not selected, despite a matching vector.
    with app.app_context():
        doc = db.session.get(Document, ids[0])
        for index, generation, model, vector in (
            (1, uuid4(), "test-model", [1, 0]),
            # Different profiles belong to separate historical generations;
            # PostgreSQL correctly rejects mixed profiles within one generation.
            (2, uuid4(), "other", [1, 0]),
            (3, uuid4(), "test-model", [1, 0, 0]),
        ):
            db.session.add(DocumentChunk(document_id=doc.id, index_generation=generation, chunk_index=index,
                                         content="Nội dung không được sử dụng", embedding_model=model, embedding=vector))
        db.session.commit()
    response = send(client, path, ids)
    assert response.status_code == 200, response.json
    excerpts = app.config["CHAT_AI"].calls[0][1]
    assert len(excerpts) == 2
    assert all("không được" not in item["text"] for item in excerpts)


def test_model_can_report_insufficient_but_used_sources_are_still_saved(rag_setup):
    app, client, path, _, _, ids = rag_setup
    app.config["CHAT_AI"] = GroundedAI(change={"answer_status": "INSUFFICIENT_CONTEXT", "citations": []})
    response = send(client, path, ids)
    assert response.status_code == 200, response.json
    assert response.json["answer_status"] == "INSUFFICIENT_CONTEXT"
    assert counts(app) == (2, 2, 0)


def test_invented_quote_for_a_real_chunk_is_rejected(rag_setup):
    app, client, path, _, _, ids = rag_setup
    ai = GroundedAI()

    def answer(*args, **kwargs):
        result = ai.answer_question(*args, **kwargs)
        result["citations"][0]["quote"] = "Trích dẫn này không có trong nguồn"
        return result

    app.config["CHAT_AI"] = type("InvalidQuote", (), {"answer_question": staticmethod(answer)})()
    response = send(client, path, ids)
    assert response.status_code == 503 and response.json["error_code"] == "CHAT_ANSWER_INVALID"
    assert counts(app) == (0, 0, 0)


@pytest.mark.parametrize("vector", [[[0, 0]], [[float("nan"), 0]], [[1]], [], [[True, 0]]])
def test_invalid_embedding_is_rejected_before_search(rag_setup, vector):
    app, client, path, _, _, ids = rag_setup
    app.config["CHAT_EMBEDDING"].embed_texts = lambda *args: vector
    response = send(client, path, ids)
    assert response.status_code == 503 and response.json["error_code"] == "EMBEDDING_RESPONSE_INVALID"
    assert app.config["CHAT_AI"].calls == []
    assert counts(app) == (0, 0, 0)


def test_context_preserves_whole_chunks_within_character_budget(rag_setup):
    app, client, path, _, _, ids = rag_setup
    with app.app_context():
        doc = db.session.get(Document, ids[0])
        db.session.execute(sa.delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))
        for index in range(8):
            db.session.add(DocumentChunk(document_id=doc.id, index_generation=doc.active_index_generation,
                                         chunk_index=index, content="SOA " * 1000, embedding=[1, 0],
                                         embedding_model="test-model"))
        # Only request the source that still has a compatible index.
        db.session.commit()
    response = send(client, path, ids[:1])
    assert response.status_code == 200, response.json
    excerpts = app.config["CHAT_AI"].calls[0][1]
    assert len(excerpts) == 6 and sum(len(item["text"]) for item in excerpts) == 24000
    assert all(item["text"] == "SOA " * 1000 for item in excerpts)


def test_default_embedding_client_is_used_and_closed(rag_setup, monkeypatch):
    from student_assistant.modules.chat import dependencies

    app, client, path, _, _, ids = rag_setup
    closed = []
    embedding = EmbeddingStub()
    embedding.close = lambda: closed.append(True)
    app.config.pop("CHAT_EMBEDDING")
    monkeypatch.setattr(dependencies, "EmbeddingClient", lambda config: embedding)
    response = send(client, path, ids)
    assert response.status_code == 200, response.json
    assert len(embedding.calls) == 1 and closed == [True]


def test_missing_embedding_configuration_fails_without_network(rag_setup):
    app, client, path, _, _, ids = rag_setup
    app.config.pop("CHAT_EMBEDDING")
    app.config.update(EMBEDDING_PROVIDER="", EMBEDDING_API_KEY="", EMBEDDING_MODEL="")
    response = send(client, path, ids)
    assert response.status_code == 503 and response.json["error_code"] == "EMBEDDING_CONFIG_INVALID"
    assert app.config["CHAT_AI"].calls == []
    assert counts(app) == (0, 0, 0)


def test_revoked_history_source_blocks_followup_before_llm(rag_setup):
    app, client, path, _, owner, ids = rag_setup
    assert send(client, path, ids[:1]).status_code == 200

    def revoke_previous_source():
        doc = db.session.get(Document, ids[0])
        app.config["CHAT_AUTH"].denied_sources.add((owner, "SOA", doc.external_doc_id))
        db.session.rollback()

    app.config["CHAT_EMBEDDING"].during = revoke_previous_source
    response = send(client, path, ids[1:])
    assert response.status_code == 403, response.json
    assert len(app.config["CHAT_AI"].calls) == 1
    assert counts(app) == (2, 1, 1)
