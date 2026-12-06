"""Integration tests for DocumentChatAdapter and POST /api/v1/documents/summarize."""

from uuid import UUID

import pytest

from test_chat_auth import consent, integrated_app, new_owner  # noqa: F401
from test_documents_auth_ai import PAYLOAD, document_stack, sync  # noqa: F401


def _install_summary_ai(stack, monkeypatch):
    from student_assistant.modules.documents import ai

    class SummaryLLM:
        def __init__(self, config):
            self.config = config

        def summarize_excerpts(self, excerpts, detail_level, topic=None):
            return {
                "summary": f"Tóm tắt ({detail_level}): {excerpts[0]['text']}",
                "citations": [{"chunk_id": excerpts[0]["chunk_id"], "quote": excerpts[0]["text"][:20]}],
            }

        def close(self):
            pass

    monkeypatch.setattr(ai, "LLMClient", SummaryLLM)


def test_summarize_persists_chat_summary_and_chunk_lookup(document_stack, monkeypatch):
    stack = document_stack
    _install_summary_ai(stack, monkeypatch)
    consent(stack.client, stack.token, purpose="DOCUMENT_SUMMARY")
    synced = sync(stack, purpose="KNOWLEDGE_QA")
    assert synced.status_code == 201, synced.json
    document_id = synced.json["id"]

    summary_resp = stack.client.post(
        "/api/v1/documents/summarize",
        json={"document_id": document_id, "detail_level": "SHORT", "course_id": "SOA"},
        headers=stack.headers,
    )
    assert summary_resp.status_code == 200, summary_resp.json
    body = summary_resp.json
    assert body["summary"].startswith("Tóm tắt (SHORT):")
    assert len(body["citations"]) == 1
    chunk_id = body["citations"][0]["chunk_id"]
    session_id = body["session_id"]

    # History in Chat should show the persisted SUMMARY message and its citations.
    history = stack.client.get(f"/api/v1/chat/sessions/{session_id}/messages", headers=stack.headers)
    assert history.status_code == 200, history.json
    assert len(history.json) == 1
    assert history.json[0]["message_type"] == "SUMMARY"
    assert history.json[0]["citations"][0]["chunk_id"] == chunk_id

    # Chunk detail can be opened via DOCUMENT_SUMMARY consent even without KNOWLEDGE_SEARCH.
    chunk_resp = stack.client.get(f"/api/v1/documents/{document_id}/chunks/{chunk_id}", headers=stack.headers)
    assert chunk_resp.status_code == 200, chunk_resp.json
    assert chunk_resp.json["document_title"] == PAYLOAD["title"]

    # Revoking DOCUMENT_SUMMARY blocks reading the summary history and chunk.
    consent(stack.client, stack.token, purpose="DOCUMENT_SUMMARY", granted=False)
    assert stack.client.get(f"/api/v1/chat/sessions/{session_id}/messages", headers=stack.headers).status_code == 403
    assert stack.client.get(f"/api/v1/documents/{document_id}/chunks/{chunk_id}", headers=stack.headers).status_code == 403


def test_summarize_rejects_mismatched_existing_session(document_stack, monkeypatch):
    stack = document_stack
    _install_summary_ai(stack, monkeypatch)
    consent(stack.client, stack.token, purpose="DOCUMENT_SUMMARY")
    document_id = sync(stack, purpose="KNOWLEDGE_QA").json["id"]

    general_chat = stack.client.post("/api/v1/chat/sessions", json={"mode": "GENERAL"}, headers=stack.headers).json
    resp = stack.client.post(
        "/api/v1/documents/summarize",
        json={"document_id": document_id, "detail_level": "DETAILED", "session_id": general_chat["id"]},
        headers=stack.headers,
    )
    assert resp.status_code == 409
    assert resp.json["error_code"] == "CHAT_MODE_CONFLICT"

    # Other owner's session returns 404 without leaking existence.
    token_b, _ = new_owner(stack.client)
    other_chat = stack.client.post(
        "/api/v1/chat/sessions", json={"mode": "COURSE_CONTEXT", "course_id": "SOA"},
        headers={"X-Session-Token": token_b},
    )
    # token_b has no Portal course access, so use GENERAL for another owner's session
    other_general = stack.client.post("/api/v1/chat/sessions", json={"mode": "GENERAL"},
                                      headers={"X-Session-Token": token_b}).json
    resp_foreign = stack.client.post(
        "/api/v1/documents/summarize",
        json={"document_id": document_id, "detail_level": "SHORT", "session_id": other_general["id"]},
        headers=stack.headers,
    )
    assert resp_foreign.status_code == 404
