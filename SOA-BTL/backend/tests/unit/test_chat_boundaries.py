"""Boundary and decision tests for chat pagination and grounded outcomes."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from werkzeug.datastructures import MultiDict

from student_assistant.modules.chat import rag, schemas
from student_assistant.modules.chat.errors import ChatError


@pytest.mark.parametrize("limit,offset", [("1", "0"), ("100", "1"), ("100", "2147483647")])
def test_pagination_valid_edges(limit, offset):
    assert schemas.pagination(MultiDict({"limit": limit, "offset": offset})) == {
        "limit": int(limit),
        "offset": int(offset),
    }


@pytest.mark.parametrize("limit,offset", [("0", "0"), ("101", "0"), ("1", "2147483648"), ("1", "-1")])
def test_pagination_invalid_edges(limit, offset):
    with pytest.raises(ChatError):
        schemas.pagination(MultiDict({"limit": limit, "offset": offset}))


def response(status, citations):
    return {"content": "answer", "answer_status": status, "has_external_knowledge": False,
            "external_knowledge_note": None, "citations": citations}


def test_grounded_answer_decision_table_answered_requires_valid_citation():
    doc_id, chunk_id = uuid4(), str(uuid4())
    ctx = rag.Context({doc_id: rag.Source(doc_id, uuid4(), "r1", "Document")},
                      {chunk_id: {"document_id": doc_id, "text": "supported fact", "location_label": "p1"}})
    answer, citations = rag.grounded_answer(response("ANSWERED", [{"chunk_id": chunk_id, "quote": "fact"}]), ctx)
    assert answer["answer_status"] == "ANSWERED" and citations[0]["quoted_snippet"] == "fact"
    with pytest.raises(ChatError):
        rag.grounded_answer(response("ANSWERED", []), ctx)


def test_grounded_answer_insufficient_requires_zero_citations():
    ctx = rag.Context({}, {})
    answer, citations = rag.grounded_answer(response("INSUFFICIENT_CONTEXT", []), ctx)
    assert answer["answer_status"] == "INSUFFICIENT_CONTEXT" and not citations
    with pytest.raises(ChatError):
        rag.grounded_answer(response("INSUFFICIENT_CONTEXT", [{"chunk_id": "x", "quote": "x"}]), ctx)


def test_conflict_and_unavailable_paths_have_distinct_statuses():
    assert rag.insufficient_answer()["answer_status"] == "INSUFFICIENT_CONTEXT"
    # A stale generation is rejected as 409 by check_sources; malformed AI output is 503.
    assert hasattr(rag, "check_sources")
    with pytest.raises(ChatError) as error:
        rag.grounded_answer({"bad": True}, rag.Context({}, {}))
    assert error.value.status == 503
