"""Unit tests for document validation, chunking and citation provenance."""

from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from werkzeug.datastructures import FileStorage

from student_assistant.modules.documents import service, summary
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


def test_chunking_keeps_paragraphs_whole_when_they_fit():
    first = "Khái niệm SOA\n" + "Dịch vụ độc lập " * 32 + "trong cùng hệ thống."
    second = "Giao tiếp\n" + "Mỗi dịch vụ công bố giao diện " * 19 + "cho bên sử dụng."
    content = f"{first}\r\n  \r\n{second}"

    assert split_sections([(content, "Trang 1")]) == [(first, "Trang 1"), (second, "Trang 1")]


def test_chunking_overlaps_a_complete_sentence_in_a_long_paragraph():
    first = "Mỗi dịch vụ quản lý " + "dữ liệu của mình, " * 29 + "theo chính sách riêng."
    shared = "Ví dụ: “Dịch vụ đăng ký quản lý hồ sơ.”"
    last = "Những dịch vụ khác " + "truy cập hồ sơ qua giao diện, " * 18 + "theo hợp đồng."
    content = f"{first} {shared} {last}"

    assert split_sections([(content, "Trang 2")]) == [
        (f"{first} {shared}", "Trang 2"),
        (f"{shared} {last}", "Trang 2"),
    ]


def test_chunking_preserves_words_in_a_sentence_longer_than_a_chunk():
    words = [f"dịch_vụ_{index:03d}" for index in range(230)]
    chunks = split_sections([(" ".join(words), "Trang 3")])

    assert len(chunks) > 1
    assert all(len(text) <= CHUNK_SIZE for text, _ in chunks)
    assert list(dict.fromkeys(word for text, _ in chunks for word in text.split())) == words


def test_sync_rejects_both_text_and_sections():
    with pytest.raises(DocumentError) as error:
        sync_sections({"raw_text": "REST", "sections": [{"text": "SOAP"}]})

    assert (error.value.status, error.value.code) == (400, "INVALID_REQUEST")


def test_search_requires_an_explicit_document_scope():
    with pytest.raises(DocumentError) as error:
        document_scope(None, None)

    assert (error.value.status, error.value.code) == (422, "DOCUMENT_SCOPE_REQUIRED")


@pytest.mark.parametrize("vectors", [None, [None], [b"abc"]])
def test_invalid_embedding_shape_returns_document_error(monkeypatch, vectors):
    adapter = SimpleNamespace(embed_texts=Mock(return_value=vectors))
    monkeypatch.setattr(service, "require_dependency", lambda name: adapter)

    with pytest.raises(DocumentError) as error:
        service.embed_texts(["SOA"], "embedding-model", 3)

    assert (error.value.status, error.value.code) == (503, "DOCUMENT_EMBEDDING_INVALID")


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


@pytest.mark.parametrize(("total_chunks", "partial"), [(24, False), (30, True)])
def test_topic_summary_reports_coverage_beyond_ranked_chunks(monkeypatch, total_chunks, partial):
    document = SimpleNamespace(
        id=uuid4(), course_id="SOA", index_status="INDEXED", active_index_generation=uuid4(),
        title="Bài giảng SOA", source_revision="v1", is_partial_content=False,
    )
    chunks = [SimpleNamespace(
        id=uuid4(), document_id=document.id, index_generation=document.active_index_generation,
        content="SOA tổ chức hệ thống theo các dịch vụ.", location_label=f"Slide {index + 1}",
    ) for index in range(24)]
    chat = SimpleNamespace(save_summary=Mock(return_value=(uuid4(), uuid4())))
    ai = SimpleNamespace(summarize_excerpts=Mock(return_value={
        "summary": "Tổng quan SOA",
        "citations": [{"chunk_id": str(chunks[0].id), "quote": "các dịch vụ"}],
    }))
    adapters = {"DOCUMENT_CHAT": chat, "DOCUMENT_AI": ai}
    session = Mock()
    session.scalar.return_value = total_chunks
    monkeypatch.setattr(summary, "db", SimpleNamespace(session=session))
    monkeypatch.setattr(summary, "scoped_documents", Mock(return_value=[document]))
    monkeypatch.setattr(summary, "ranked_chunks", Mock(return_value=([(chunk,) for chunk in chunks], [document])))
    monkeypatch.setattr(summary, "require_dependency", adapters.__getitem__)

    result = summary.summarize_documents(uuid4(), [document.id], document.course_id, "SOA", "SHORT", None)

    assert result["is_partial_content"] is partial
    assert ("chưa được bao phủ" in result["coverage_note"]) is partial
    assert chat.save_summary.call_args.kwargs["is_partial_content"] is partial
    assert len(ai.summarize_excerpts.call_args.args[0]) == 24
