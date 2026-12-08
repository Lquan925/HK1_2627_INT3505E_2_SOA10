"""Send-question API with real SQL storage and a deterministic AI test double."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa

from test_chat import ROOT, chat_app, create, headers  # noqa: F401
from test_chat_auth import integrated_app, new_chat, new_owner  # noqa: F401
from student_assistant.extensions import db
from student_assistant.integrations.llm import LLMError
from student_assistant.modules.auth.models import ClientSession
from student_assistant.modules.chat import repository
from student_assistant.modules.chat.models import ChatMessage, ChatSession


ANSWER = {
    "content": "SOA tổ chức ứng dụng thành các dịch vụ.",
    "answer_status": "ANSWERED",
    "has_external_knowledge": True,
    "external_knowledge_note": "Kiến thức chung, không dựa trên tài liệu Portal.",
    "citations": [],
}


class AIStub:
    def __init__(self, answer=None, error=None, during_call=None):
        self.answer = deepcopy(ANSWER if answer is None else answer)
        self.error = error
        self.during_call = during_call
        self.calls = []
        self.closed = False

    def answer_question(self, question, excerpts, *, history, mode):
        self.calls.append({"question": question, "excerpts": excerpts, "history": history, "mode": mode})
        if self.during_call:
            self.during_call()
        if self.error:
            raise self.error
        return deepcopy(self.answer)

    def close(self):
        self.closed = True


def setup_send(app, *, mode="GENERAL", **values):
    client = app.test_client()
    session = create(client, mode, **values)
    return client, f'{ROOT}/{session["id"]}/messages', UUID(session["id"])


def count_messages(app, session_id):
    with app.app_context():
        return db.session.scalar(sa.select(sa.func.count()).select_from(ChatMessage).where(
            ChatMessage.chat_session_id == session_id,
        ))


def test_send_persists_question_answer_and_followup_history(chat_app):
    client, path, session_id = setup_send(chat_app)
    ai = chat_app.config["CHAT_AI"] = AIStub()
    response = client.post(path, json={"content": "  SOA là gì?  "}, headers=headers())
    assert response.status_code == 200, response.json
    assert response.json["role"] == "ASSISTANT"
    assert response.json["content"] == ANSWER["content"]
    assert response.json["citations"] == []
    assert response.json["answer_status"] == "ANSWERED"
    assert response.json["has_external_knowledge"] is True
    assert response.json["message_type"] == "CHAT"
    assert response.json["is_partial_content"] is False
    assert response.json["coverage_note"] is None
    assert response.json["created_at"].endswith("Z")
    assert ai.calls == [{"question": "SOA là gì?", "excerpts": [], "history": [], "mode": "GENERAL"}]
    history = client.get(path, headers=headers()).json
    assert [item["role"] for item in history] == ["USER", "ASSISTANT"]
    assert history[0]["content"] == "SOA là gì?"
    assert history[0]["answer_status"] is None
    assert history[0]["has_external_knowledge"] is False
    assert history[1] == response.json
    response = client.post(path, json={"content": "Cho ví dụ"}, headers=headers())
    assert response.status_code == 200, response.json
    assert ai.calls[-1]["history"] == [
        {"role": "user", "content": "SOA là gì?"},
        {"role": "assistant", "content": ANSWER["content"]},
    ]
    assert count_messages(chat_app, session_id) == 4
    # The endpoint borrows configured adapters; it must not close a shared one.
    assert not ai.closed


@pytest.mark.parametrize("payload", [
    None, [], {}, {"content": None}, {"content": 7}, {"content": " "},
    {"content": "x" * 4001}, {"content": "x\x00y"}, {"content": "\ud800"},
    {"content": "Q", "owner_id": str(uuid4())},
    {"content": "Q", "document_ids": None}, {"content": "Q", "document_ids": []},
    {"content": "Q", "document_ids": [str(uuid4())]},
])
def test_invalid_general_request_never_calls_ai_or_writes(chat_app, payload):
    client, path, session_id = setup_send(chat_app)
    ai = chat_app.config["CHAT_AI"] = AIStub()
    response = client.post(path, json=payload, headers=headers())
    assert response.status_code == 400, response.json
    assert ai.calls == []
    assert count_messages(chat_app, session_id) == 0


def test_malformed_non_json_oversize_and_query_are_rejected(chat_app):
    client, path, session_id = setup_send(chat_app)
    ai = chat_app.config["CHAT_AI"] = AIStub()
    for body, content_type in [('{"content":', "application/json"), ("Q", "text/plain")]:
        assert client.post(path, data=body, content_type=content_type, headers=headers()).status_code == 400
    assert client.post(path + "?owner_id=forged", json={"content": "Q"}, headers=headers()).status_code == 400
    response = client.post(path, json={"content": "x" * 33000}, headers=headers())
    assert response.status_code == 413
    assert response.json["error_code"] == "REQUEST_TOO_LARGE"
    assert ai.calls == []
    assert count_messages(chat_app, session_id) == 0


def test_maximum_question_length_is_accepted(chat_app):
    client, path, _ = setup_send(chat_app)
    ai = chat_app.config["CHAT_AI"] = AIStub()
    assert client.post(path, json={"content": "x" * 4000}, headers=headers()).status_code == 200
    assert len(ai.calls[0]["question"]) == 4000


def test_send_requires_valid_token_owner_and_session_uuid(chat_app):
    client, path, session_id = setup_send(chat_app)
    ai = chat_app.config["CHAT_AI"] = AIStub()
    for token in [None, "", "bad"]:
        response = client.post(path, json={"content": "Q"}, headers={} if token is None else headers(token))
        assert response.status_code == 401
    other = client.post(path, json={"content": "Q"}, headers=headers("token-b"))
    missing = client.post(f"{ROOT}/{uuid4()}/messages", json={"content": "Q"}, headers=headers())
    assert other.status_code == missing.status_code == 404
    assert other.json == missing.json
    assert client.post(f"{ROOT}/bad-uuid/messages", json={"content": "Q"}, headers=headers()).status_code == 400
    assert ai.calls == []
    assert count_messages(chat_app, session_id) == 0


@pytest.mark.parametrize("status,code", [(504, "LLM_TIMEOUT"), (503, "LLM_UNAVAILABLE"), (422, "LLM_REFUSED")])
def test_provider_error_preserves_safe_error_and_no_partial_pair(chat_app, status, code):
    client, path, session_id = setup_send(chat_app)
    chat_app.config["CHAT_AI"] = AIStub(error=LLMError(status, code, "Dịch vụ AI không thể xử lý yêu cầu."))
    response = client.post(path, json={"content": "Q"}, headers=headers())
    assert response.status_code == status, response.json
    assert response.json["error_code"] == code
    assert count_messages(chat_app, session_id) == 0


@pytest.mark.parametrize("change", [
    {"content": ""}, {"content": "x" * 12001}, {"answer_status": "OTHER"},
    {"has_external_knowledge": False}, {"has_external_knowledge": 1},
    {"external_knowledge_note": None}, {"external_knowledge_note": " "},
    {"external_knowledge_note": "x" * 2001},
    {"citations": [{"chunk_id": str(uuid4()), "quote": "fake"}]}, {"citations": None},
])
def test_invalid_ai_answer_is_rejected_without_storage(chat_app, change):
    client, path, session_id = setup_send(chat_app)
    chat_app.config["CHAT_AI"] = AIStub(answer={**ANSWER, **change})
    response = client.post(path, json={"content": "Q"}, headers=headers())
    assert response.status_code == 503, response.json
    assert response.json["error_code"] == "CHAT_ANSWER_INVALID"
    assert count_messages(chat_app, session_id) == 0


@pytest.mark.parametrize("mutation", ["revoked", "expired"])
def test_session_revoked_or_expired_during_llm_call_is_not_saved(chat_app, mutation):
    client, path, session_id = setup_send(chat_app)
    owner_id = chat_app.config["CHAT_AUTH"].tokens["token-a"]

    def change_owner():
        owner = db.session.get(ClientSession, owner_id)
        if mutation == "revoked":
            owner.revoked_at = datetime.now(timezone.utc)
        else:
            owner.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.session.commit()

    chat_app.config["CHAT_AI"] = AIStub(during_call=change_owner)
    response = client.post(path, json={"content": "Q"}, headers=headers())
    assert response.status_code == 401, response.json
    assert count_messages(chat_app, session_id) == 0


@pytest.mark.parametrize("document_ids", [None, []])
def test_course_requires_document_scope(chat_app, document_ids):
    client, path, session_id = setup_send(chat_app, mode="COURSE_CONTEXT", course_id="SOA")
    ai = chat_app.config["CHAT_AI"] = AIStub()
    payload = {"content": "Q"}
    if document_ids is not None:
        payload["document_ids"] = document_ids
    response = client.post(path, json=payload, headers=headers())
    assert response.status_code == (422 if document_ids is None else 400), response.json
    if document_ids is None:
        assert response.json["error_code"] == "CHAT_DOCUMENT_SCOPE_REQUIRED"
    assert ai.calls == []
    assert count_messages(chat_app, session_id) == 0


@pytest.mark.parametrize("ids", [None, "bad", ["bad"], [str(uuid4())] * 2, [str(uuid4()) for _ in range(101)]])
def test_course_rejects_invalid_document_scope(chat_app, ids):
    client, path, session_id = setup_send(chat_app, mode="COURSE_CONTEXT", course_id="SOA")
    ai = chat_app.config["CHAT_AI"] = AIStub()
    response = client.post(path, json={"content": "Q", "document_ids": ids}, headers=headers())
    assert response.status_code == 400, response.json
    assert ai.calls == []
    assert count_messages(chat_app, session_id) == 0


def test_course_unknown_document_is_denied_before_ai(chat_app):
    client, path, session_id = setup_send(chat_app, mode="COURSE_CONTEXT", course_id="SOA")
    ai = chat_app.config["CHAT_AI"] = AIStub()
    response = client.post(path, json={"content": "Q", "document_ids": [str(uuid4())]}, headers=headers())
    assert response.status_code == 403, response.json
    assert response.json["error_code"] == "CHAT_ACCESS_DENIED"
    assert ai.calls == []
    assert count_messages(chat_app, session_id) == 0


def test_multi_course_summary_session_rejects_chat(chat_app):
    client = chat_app.test_client()
    with chat_app.app_context():
        session = ChatSession(client_session_id=chat_app.config["CHAT_AUTH"].tokens["token-a"],
                              mode="MULTI_COURSE_SUMMARY")
        db.session.add(session)
        db.session.commit()
        session_id = session.id
    ai = chat_app.config["CHAT_AI"] = AIStub()
    response = client.post(f"{ROOT}/{session_id}/messages", json={"content": "Q"}, headers=headers())
    assert response.status_code == 409, response.json
    assert response.json["error_code"] == "CHAT_MODE_CONFLICT"
    assert ai.calls == []
    assert count_messages(chat_app, session_id) == 0


@pytest.mark.parametrize("content_size,expected_count", [(10, 20), (7000, 3)])
def test_history_uses_recent_messages_in_order_with_bounded_size(chat_app, content_size, expected_count):
    client, path, session_id = setup_send(chat_app)
    owner_id = chat_app.config["CHAT_AUTH"].tokens["token-a"]
    with chat_app.app_context():
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for index in range(24):
            message = repository.add_message(
                owner_id, session_id, role="USER", content=f"{index:02d}" + "x" * (content_size - 2),
            )
            message.created_at = start + timedelta(seconds=index)
        db.session.commit()
    ai = chat_app.config["CHAT_AI"] = AIStub()
    response = client.post(path, json={"content": "Q"}, headers=headers())
    assert response.status_code == 200, response.json
    history = ai.calls[0]["history"]
    assert len(history) == expected_count
    assert sum(len(item["content"]) for item in history) <= 24000
    assert [int(item["content"][:2]) for item in history] == list(range(24 - expected_count, 24))


def test_default_llm_is_created_from_config_and_closed(chat_app, monkeypatch):
    from student_assistant.modules.chat import dependencies

    client, path, _ = setup_send(chat_app)
    ai = AIStub()
    received = []

    def build(config):
        received.append(config)
        return ai

    chat_app.config.pop("CHAT_AI", None)
    monkeypatch.setattr(dependencies, "LLMClient", build)
    response = client.post(path, json={"content": "Q"}, headers=headers())
    assert response.status_code == 200, response.json
    assert received == [chat_app.config]
    assert ai.closed


def test_default_llm_is_closed_on_provider_failure(chat_app, monkeypatch):
    from student_assistant.modules.chat import dependencies

    client, path, session_id = setup_send(chat_app)
    ai = AIStub(error=LLMError(504, "LLM_TIMEOUT", "Dịch vụ AI phản hồi quá thời gian."))
    chat_app.config.pop("CHAT_AI", None)
    monkeypatch.setattr(dependencies, "LLMClient", lambda config: ai)
    response = client.post(path, json={"content": "Q"}, headers=headers())
    assert response.status_code == 504
    assert ai.closed
    assert count_messages(chat_app, session_id) == 0


def test_missing_llm_configuration_fails_without_storage(chat_app):
    client, path, session_id = setup_send(chat_app)
    chat_app.config.pop("CHAT_AI", None)
    chat_app.config.update(LLM_PROVIDER="", LLM_API_KEY="", LLM_MODEL="")
    response = client.post(path, json={"content": "Q"}, headers=headers())
    assert response.status_code == 503, response.json
    assert response.json["error_code"] == "LLM_CONFIG_INVALID"
    assert count_messages(chat_app, session_id) == 0
    # Missing AI configuration must leave non-AI endpoints usable.
    assert client.get(path, headers=headers()).json == []


def test_explicitly_disabled_ai_fails_without_storage(chat_app):
    client, path, session_id = setup_send(chat_app)
    chat_app.config["CHAT_AI"] = None
    response = client.post(path, json={"content": "Q"}, headers=headers())
    assert response.status_code == 503, response.json
    assert response.json["error_code"] == "CHAT_DEPENDENCY_UNAVAILABLE"
    assert count_messages(chat_app, session_id) == 0


def test_ai_call_holds_no_database_transaction(chat_app):
    client, path, _ = setup_send(chat_app)

    def check_transaction():
        assert not db.session().in_transaction()

    chat_app.config["CHAT_AI"] = AIStub(during_call=check_transaction)
    response = client.post(path, json={"content": "Q"}, headers=headers())
    assert response.status_code == 200, response.json


def test_history_change_during_ai_call_requires_retry(chat_app):
    client, path, session_id = setup_send(chat_app)
    owner_id = chat_app.config["CHAT_AUTH"].tokens["token-a"]

    def competing_message():
        repository.add_message(owner_id, session_id, role="USER", content="Tin nhắn từ request khác")
        db.session.commit()

    chat_app.config["CHAT_AI"] = AIStub(during_call=competing_message)
    response = client.post(path, json={"content": "Câu hỏi dùng lịch sử cũ"}, headers=headers())
    assert response.status_code == 409, response.json
    assert response.json["error_code"] == "CHAT_HISTORY_CHANGED"
    history = client.get(path, headers=headers()).json
    assert [item["content"] for item in history] == ["Tin nhắn từ request khác"]
    assert count_messages(chat_app, session_id) == 1


def test_assistant_write_failure_rolls_back_flushed_user_message(chat_app, monkeypatch):
    client, path, session_id = setup_send(chat_app)
    chat_app.config["CHAT_AI"] = AIStub()
    add_message = repository.add_message

    def fail_assistant(*args, **values):
        if values["role"] == "ASSISTANT":
            # Verify the USER insert reached SQL before failure, then require rollback.
            assert db.session.scalar(sa.select(sa.func.count()).select_from(ChatMessage)) == 1
            raise RuntimeError("simulated assistant storage failure")
        return add_message(*args, **values)

    monkeypatch.setattr(repository, "add_message", fail_assistant)
    response = client.post(path, json={"content": "Q"}, headers=headers())
    assert response.status_code == 500, response.json
    assert response.json["error_code"] == "INTERNAL_ERROR"
    assert "simulated" not in response.get_data(as_text=True)
    assert count_messages(chat_app, session_id) == 0


def test_real_issued_token_can_send_and_revocation_blocks_next_request(integrated_app):
    client = integrated_app.test_client()
    token, _owner = new_owner(client)
    session = new_chat(client, token)
    path = f'{ROOT}/{session["id"]}/messages'
    ai = integrated_app.config["CHAT_AI"] = AIStub()
    session_headers = {"X-Session-Token": token}
    response = client.post(path, json={"content": "SOA là gì?"}, headers=session_headers)
    assert response.status_code == 200, response.json
    assert count_messages(integrated_app, UUID(session["id"])) == 2
    assert client.delete("/api/v1/client-sessions/current", headers=session_headers).status_code == 204
    response = client.post(path, json={"content": "Câu tiếp theo"}, headers=session_headers)
    assert response.status_code == 401, response.json
    assert len(ai.calls) == 1
    assert count_messages(integrated_app, UUID(session["id"])) == 2
