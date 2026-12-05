"""Unit tests for Recommendations / LearningAnalysis (UC10) schemas and rules."""

from uuid import uuid4

import pytest

from student_assistant.errors import ApiError
from student_assistant.modules.recommendations.schemas import parse_create_analysis
from student_assistant.modules.recommendations import service as rec_service


def test_parse_create_analysis_validates_evidence_and_document_ids():
    doc_id = str(uuid4())
    parsed = parse_create_analysis({
        "course_id": "INT3306",
        "focus_topic": "REST",
        "evidence": [
            {
                "external_quiz_id": "q1",
                "question_number": 2,
                "question_text": "Mã lỗi 422 dùng khi nào?",
                "student_answer": "Khi sai cú pháp.",
                "official_points": 0,
                "max_points": 1,
                "data_source": "MANUAL",
            }
        ],
        "document_ids": [doc_id],
    })
    assert parsed.course_id == "INT3306"
    assert parsed.document_ids and str(parsed.document_ids[0]) == doc_id

    with pytest.raises(ApiError) as exc_info:
        parse_create_analysis({"course_id": "INT3306", "document_ids": [doc_id, doc_id]})
    assert exc_info.value.status_code == 400


def test_create_analysis_requires_detailed_evidence(monkeypatch):
    parsed = parse_create_analysis({"course_id": "INT3306"})
    monkeypatch.setattr(rec_service, "_collect_stored_evidence", lambda _o, _c: [])
    with pytest.raises(ApiError) as exc_info:
        rec_service.create_analysis(uuid4(), parsed)
    assert exc_info.value.status_code == 422
    assert exc_info.value.error_code == "INSUFFICIENT_LEARNING_DATA"
