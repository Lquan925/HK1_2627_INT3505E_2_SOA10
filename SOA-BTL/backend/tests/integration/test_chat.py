"""Exercise Chat routes against real SQL storage, without LLM/network calls.

SQLite runs by default. TEST_DATABASE_URL / TEST_DB_HOST also enables a second
run on PostgreSQL using migrations in a random disposable schema.
Only the unfinished Auth adapter is a test double.
"""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from uuid import UUID, uuid4

from flask_migrate import upgrade
import pytest
import sqlalchemy as sa

from student_assistant import create_app
from student_assistant.extensions import db
from student_assistant.modules.auth.models import ClientSession
from student_assistant.modules.chat import repository
from student_assistant.modules.chat.errors import ChatError
from student_assistant.modules.chat.models import ChatCitation, ChatMessage, ChatSession, MessageDocument
from student_assistant.modules.documents.models import Document, DocumentAccess, DocumentChunk


ROOT = "/api/v1/chat/sessions"
NOW = datetime.now(timezone.utc)


class TestAuth:
    __test__ = False

    def __init__(self, owner_a, owner_b):
        self.tokens = {"token-a": owner_a, "token-b": owner_b}
        self.courses = {(owner, course) for owner in (owner_a, owner_b) for course in ("SOA", "DB")}
        self.denied_consents = set()
        self.denied_sources = set()

    def authenticate(self, token):
        return self.tokens.get(token)

    def can_access_course(self, owner, course):
        return (owner, course) in self.courses

    def consent_clause(self, owner, course, purpose):
        return sa.literal((owner, course, purpose) not in self.denied_consents)

    def can_access_source(self, owner, course, external):
        return (owner, course, external) not in self.denied_sources


@pytest.fixture(params=["sqlite", "postgresql"])
def chat_app(request, tmp_path):
    admin = None
    schema = None
    options = {}
    if request.param == "postgresql":
        url = os.getenv("TEST_DATABASE_URL")
        if not url and os.getenv("TEST_DB_HOST"):
            url = sa.URL.create(
                "postgresql+psycopg", username=os.getenv("TEST_DB_USER", "ai_student_assistant"),
                password=os.getenv("TEST_DB_PASSWORD"), host=os.environ["TEST_DB_HOST"],
                port=int(os.getenv("TEST_DB_PORT", "5432")), database=os.getenv("TEST_DB_NAME", "ai_student_assistant"),
            )
        if not url:
            pytest.skip("Set TEST_DATABASE_URL or TEST_DB_HOST to test Chat on PostgreSQL")
        if sa.engine.make_url(url).get_backend_name() != "postgresql":
            pytest.fail("Chat PostgreSQL tests require a PostgreSQL URL")
        schema = "chat_test_" + uuid4().hex
        admin = sa.create_engine(url)
        with admin.begin() as conn:
            conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
        options = {"connect_args": {"options": f"-csearch_path={schema},public"}}
    else:
        url = sa.URL.create("sqlite", database=str(tmp_path / "chat.sqlite"))
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": url, "SQLALCHEMY_ENGINE_OPTIONS": options})
    try:
        with app.app_context():
            if schema:
                upgrade(directory=str(Path(__file__).resolve().parents[2] / "migrations"))
            else:
                @sa.event.listens_for(db.engine, "connect")
                def sqlite_functions(conn, _record):
                    conn.create_function("btrim", 1, lambda value: value.strip() if value is not None else None)
                    conn.execute("PRAGMA foreign_keys=ON")

                tables = [model.__table__ for model in (
                    ClientSession, Document, DocumentAccess, DocumentChunk,
                    ChatSession, ChatMessage, MessageDocument, ChatCitation,
                )]
                db.metadata.create_all(db.engine, tables=tables)
            owners = [ClientSession(token_hash=uuid4().hex, created_at=NOW, expires_at=NOW + timedelta(days=1))
                      for _ in range(2)]
            db.session.add_all(owners)
            db.session.commit()
            app.config["CHAT_AUTH"] = TestAuth(owners[0].id, owners[1].id)
        yield app
    finally:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()
        if admin is not None:
            try:
                with admin.begin() as conn:
                    conn.execute(sa.text(f'DROP SCHEMA "{schema}" CASCADE'))
            finally:
                admin.dispose()


def headers(token="token-a"):
    return {"X-Session-Token": token}


def create(client, mode="GENERAL", token="token-a", **values):
    response = client.post(ROOT, json={"mode": mode, **values}, headers=headers(token))
    assert response.status_code == 201, response.json
    return response.json


def test_create_persists_and_other_owner_cannot_list_or_read(chat_app):
    client = chat_app.test_client()
    general = create(client)
    course = create(client, "COURSE_CONTEXT", course_id="SOA", course_name="Kiến trúc hướng dịch vụ")
    assert general["course_id"] is None and general["course_name"] is None
    assert general["created_at"].endswith("Z")
    assert course["course_id"] == "SOA"
    with chat_app.app_context():
        assert db.session.get(ChatSession, UUID(general["id"])).mode == "GENERAL"
    # A new request/context reads persisted data, not a Python in-memory list.
    assert len(client.get(ROOT, headers=headers()).json) == 2
    assert client.get(ROOT, headers=headers("token-b")).json == []
    path = f'{ROOT}/{general["id"]}/messages'
    assert client.get(path, headers=headers()).json == []
    foreign = client.get(path, headers=headers("token-b"))
    missing = client.get(f"{ROOT}/{uuid4()}/messages", headers=headers("token-b"))
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json == missing.json


def test_session_filters_and_stable_pagination(chat_app):
    client = chat_app.test_client()
    create(client)
    course = create(client, "COURSE_CONTEXT", course_id="SOA")
    create(client, "COURSE_CONTEXT", course_id="DB")
    assert client.get(ROOT + "?course_id=SOA&mode=COURSE_CONTEXT", headers=headers()).json == [course]
    first = client.get(ROOT + "?limit=1", headers=headers()).json
    second = client.get(ROOT + "?limit=1&offset=1", headers=headers()).json
    all_sessions = client.get(ROOT, headers=headers()).json
    assert first + second == all_sessions[:2]
    assert first != second


@pytest.mark.parametrize("token", [None, "", "wrong-token"])
def test_missing_or_bad_token_is_401(chat_app, token):
    client = chat_app.test_client()
    response = client.get(ROOT, headers={} if token is None else headers(token))
    assert response.status_code == 401
    assert response.json["error_code"] == "INVALID_SESSION"


@pytest.mark.parametrize("state", ["expired", "revoked", "unknown-owner"])
def test_adapter_cannot_bypass_db_session_validity(chat_app, state):
    with chat_app.app_context():
        auth = chat_app.config["CHAT_AUTH"]
        owner = db.session.get(ClientSession, auth.tokens["token-a"])
        if state == "expired":
            owner.created_at = NOW - timedelta(days=2)
            owner.expires_at = NOW - timedelta(days=1)
        elif state == "revoked":
            owner.revoked_at = NOW
        else:
            auth.tokens["token-a"] = uuid4()
        db.session.commit()
    assert chat_app.test_client().get(ROOT, headers=headers()).status_code == 401


def test_missing_auth_is_503_and_no_token_is_still_401(chat_app):
    chat_app.config.pop("CHAT_AUTH")
    client = chat_app.test_client()
    assert client.get(ROOT).status_code == 401
    response = client.get(ROOT, headers=headers())
    assert response.status_code == 503
    assert response.json["error_code"] == "CHAT_DEPENDENCY_UNAVAILABLE"


@pytest.mark.parametrize("payload", [
    None, [], {}, {"mode": "MULTI_COURSE_SUMMARY"}, {"mode": "OTHER"},
    {"mode": "GENERAL", "course_id": "SOA"}, {"mode": "GENERAL", "course_name": "SOA"},
    {"mode": "COURSE_CONTEXT"}, {"mode": "COURSE_CONTEXT", "course_id": " "},
    {"mode": "COURSE_CONTEXT", "course_id": 1}, {"mode": "GENERAL", "owner_id": "forged"},
])
def test_invalid_create_body_does_not_persist(chat_app, payload):
    client = chat_app.test_client()
    response = client.post(ROOT, json=payload, headers=headers())
    assert response.status_code == 400
    assert response.json["error_code"] == "INVALID_REQUEST"
    assert client.get(ROOT, headers=headers()).json == []


def test_malformed_json_and_oversized_body(chat_app):
    client = chat_app.test_client()
    response = client.post(ROOT, data='{"mode":', content_type="application/json", headers=headers())
    assert response.status_code == 400
    response = client.post(ROOT, json={"mode": "GENERAL", "extra": "x" * 17000}, headers=headers())
    assert response.status_code == 413
    assert response.json["error_code"] == "REQUEST_TOO_LARGE"


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "limit=x", "offset=-1", "offset=2147483648",
                                      "mode=OTHER", "course_id=", "limit=1&limit=2"])
def test_bad_session_query_is_400(chat_app, query):
    response = chat_app.test_client().get(ROOT + "?" + query, headers=headers())
    assert response.status_code == 400


def test_disallowed_course_cannot_be_selected_or_read(chat_app):
    client = chat_app.test_client()
    assert client.post(ROOT, json={"mode": "COURSE_CONTEXT", "course_id": "PRIVATE"},
                       headers=headers()).status_code == 403
    course = create(client, "COURSE_CONTEXT", course_id="SOA")
    auth = chat_app.config["CHAT_AUTH"]
    auth.courses.remove((auth.tokens["token-a"], "SOA"))
    assert client.get(f'{ROOT}/{course["id"]}/messages', headers=headers()).status_code == 403
    # GENERAL needs neither a Portal course nor document consent.
    create(client)


def test_internal_message_storage_round_trips_and_is_transactional(chat_app):
    client = chat_app.test_client()
    session = create(client)
    with chat_app.app_context():
        owner = chat_app.config["CHAT_AUTH"].tokens["token-a"]
        user = repository.add_message(owner, UUID(session["id"]), role="USER", content="SOA là gì?")
        answer = repository.add_message(
            owner, UUID(session["id"]), role="ASSISTANT", content="Giải thích kiến thức chung.",
            answer_status="ANSWERED", has_external_knowledge=True,
            external_knowledge_note="Không dựa trên tài liệu Portal.",
        )
        user.created_at = NOW
        answer.created_at = NOW + timedelta(seconds=1)
        db.session.commit()
        repository.add_message(owner, UUID(session["id"]), role="USER", content="Không được commit")
        db.session.rollback()
        with pytest.raises(ChatError):
            repository.add_message(chat_app.config["CHAT_AUTH"].tokens["token-b"], UUID(session["id"]),
                                   role="USER", content="Không được ghi vào phiên A")
    path = f'{ROOT}/{session["id"]}/messages'
    result = client.get(path, headers=headers()).json
    assert [item["role"] for item in result] == ["USER", "ASSISTANT"]
    assert result[0]["answer_status"] is None and result[0]["citations"] == []
    assert result[1]["has_external_knowledge"] is True
    assert result[1]["message_type"] == "CHAT" and result[1]["coverage_note"] is None
    assert client.get(path + "?limit=1&offset=1", headers=headers()).json == result[1:]
    assert client.get(path + "?limit=0", headers=headers()).status_code == 400
    assert client.get(ROOT + "/invalid-uuid/messages", headers=headers()).status_code == 400


def source_history(app, client, *, summary=True):
    session = create(client, "COURSE_CONTEXT", course_id="SOA")
    with app.app_context():
        owner = app.config["CHAT_AUTH"].tokens["token-a"]
        document = Document(client_session_id=owner, course_id="SOA", external_doc_id=uuid4().hex,
                            title="Tiêu đề hiện tại", index_status="PENDING")
        db.session.add(document)
        db.session.flush()
        db.session.add(DocumentAccess(document_id=document.id, access_status="ALLOWED", permission_source="TEST"))
        chunk = DocumentChunk(document_id=document.id, index_generation=uuid4(), chunk_index=0,
                              content="SOA gồm các dịch vụ.", embedding=[1, 0], embedding_model="test-model")
        db.session.add(chunk)
        db.session.flush()
        message = repository.add_message(
            owner, UUID(session["id"]), role="ASSISTANT", content="SOA gồm các dịch vụ.",
            answer_status="ANSWERED", message_type="SUMMARY" if summary else "CHAT",
            is_partial_content=summary, coverage_note="Chỉ bao phủ một phần tài liệu." if summary else None,
        )
        purpose = "DOCUMENT_SUMMARY" if summary else "KNOWLEDGE_QA"
        db.session.add(MessageDocument(message_id=message.id, document_id=document.id, used_purpose=purpose,
                                       source_revision_snapshot="v1"))
        db.session.flush()
        db.session.add(ChatCitation(message_id=message.id, chunk_id=chunk.id,
                                    quoted_snippet="các dịch vụ", document_title_snapshot="Tiêu đề lúc trả lời",
                                    location_label="Slide 3"))
        ids = document.id, chunk.id, document.external_doc_id
        db.session.commit()
    return session, ids


@pytest.mark.parametrize("summary", [False, True])
def test_history_preserves_citation_snapshots_and_summary_flags(chat_app, summary):
    client = chat_app.test_client()
    session, (document_id, chunk_id, _) = source_history(chat_app, client, summary=summary)
    response = client.get(f'{ROOT}/{session["id"]}/messages', headers=headers())
    assert response.status_code == 200, response.json
    item, = response.json
    assert item["is_partial_content"] is summary
    assert item["coverage_note"] == ("Chỉ bao phủ một phần tài liệu." if summary else None)
    assert item["citations"] == [{
        "document_id": str(document_id), "chunk_id": str(chunk_id),
        "document_title": "Tiêu đề lúc trả lời", "location_label": "Slide 3", "quoted_snippet": "các dịch vụ",
    }]


@pytest.mark.parametrize("lost_permission", ["consent", "source", "access-record", "uncited-source"])
def test_revoked_source_blocks_even_later_uncited_history_pages(chat_app, lost_permission):
    client = chat_app.test_client()
    session, (document_id, _, external_id) = source_history(chat_app, client)
    auth = chat_app.config["CHAT_AUTH"]
    owner = auth.tokens["token-a"]
    with chat_app.app_context():
        # A later question can disclose earlier source information; protect all pages.
        later = repository.add_message(owner, UUID(session["id"]), role="USER", content="Giải thích thêm nội dung trên")
        later.created_at = NOW + timedelta(hours=1)
        if lost_permission == "consent":
            auth.denied_consents.add((owner, "SOA", "DOCUMENT_SUMMARY"))
        elif lost_permission == "source":
            auth.denied_sources.add((owner, "SOA", external_id))
        elif lost_permission == "access-record":
            db.session.get(DocumentAccess, document_id).access_status = "DENIED"
        else:
            # Citation absence must not bypass checks on message_documents.
            db.session.execute(sa.delete(ChatCitation))
            auth.denied_sources.add((owner, "SOA", external_id))
        db.session.commit()
    response = client.get(f'{ROOT}/{session["id"]}/messages?limit=1&offset=1', headers=headers())
    assert response.status_code == 403
    assert response.json["error_code"] == "CHAT_ACCESS_DENIED"
    assert "các dịch vụ" not in response.get_data(as_text=True)
