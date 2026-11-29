"""Unit tests for document validation, chunking and citation provenance."""

from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from werkzeug.datastructures import FileStorage

from student_assistant.modules.documents.errors import DocumentError
from student_assistant.modules.documents.extraction import extract_upload
from student_assistant.modules.documents.schemas import document_scope, sync_sections
from student_assistant.modules.documents.service import CHUNK_OVERLAP, CHUNK_SIZE, split_sections
from student_assistant.modules.documents.summary import build_citations


def test_chunking_keeps_overlap_and_source_labels():
    long_text = "x" * (CHUNK_SIZE - CHUNK_OVERLAP) + "y" * CHUNK_OVERLAP + "z"

    chunks = split_sections([(long_text, "Slide 1"), ("Phần kết", "Slide 2")])

    assert chunks == [
        (long_text[:CHUNK_SIZE], "Slide 1"),
        ("y" * CHUNK_OVERLAP + "z", "Slide 1"),
        ("Phần kết", "Slide 2"),
    ]


def test_sync_rejects_both_text_and_sections():
    with pytest.raises(DocumentError) as error:
        sync_sections({"raw_text": "REST", "sections": [{"text": "SOAP"}]})

    assert (error.value.status, error.value.code) == (400, "INVALID_REQUEST")


def test_search_requires_an_explicit_document_scope():
    with pytest.raises(DocumentError) as error:
        document_scope(None, None)

    assert (error.value.status, error.value.code) == (422, "DOCUMENT_SCOPE_REQUIRED")


def test_txt_upload_decodes_vietnamese():
    content = "Kiến trúc hướng dịch vụ"
    upload = FileStorage(BytesIO(content.encode("utf-8-sig")), filename="notes.txt")

    assert extract_upload(upload) == ([(content, None)], False)


def test_txt_upload_rejects_invalid_utf8():
    upload = FileStorage(BytesIO(b"\xff"), filename="notes.txt")
    with pytest.raises(DocumentError) as error:
        extract_upload(upload)

    assert (error.value.status, error.value.code) == (422, "DOCUMENT_UNREADABLE")


@pytest.fixture
def citation_source():
    chunk = SimpleNamespace(
        id=uuid4(), document_id=uuid4(),
        content="SOA tổ chức hệ thống theo các dịch vụ.", location_label="Slide 3",
    )
    return chunk, {chunk.document_id: SimpleNamespace(title="Bài giảng SOA")}


def test_citation_preserves_source_and_location(citation_source):
    chunk, documents = citation_source
    response = {
        "summary": "Tổng quan SOA",
        "citations": [{"chunk_id": str(chunk.id), "quote": "các dịch vụ"}],
    }

    summary, citations = build_citations(response, [chunk], documents)

    assert summary == "Tổng quan SOA"
    assert citations == [{
        "document_id": str(chunk.document_id),
        "chunk_id": str(chunk.id),
        "document_title": "Bài giảng SOA",
        "quoted_snippet": "các dịch vụ",
        "location_label": "Slide 3",
    }]


@pytest.mark.parametrize("invalid_source", ["chunk", "quote"])
def test_citation_rejects_unknown_chunk_or_invented_quote(citation_source, invalid_source):
    chunk, documents = citation_source
    response = {
        "summary": "Tổng quan SOA",
        "citations": [{
            "chunk_id": str(uuid4() if invalid_source == "chunk" else chunk.id),
            "quote": "trích dẫn không có trong nguồn" if invalid_source == "quote" else "các dịch vụ",
        }],
    }

    with pytest.raises(DocumentError) as error:
        build_citations(response, [chunk], documents)

    assert error.value.code == "DOCUMENT_SUMMARY_INVALID"
