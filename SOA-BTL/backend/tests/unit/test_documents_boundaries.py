"""Boundary and decision tests for document inputs and provenance."""
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from werkzeug.datastructures import FileStorage

from student_assistant.modules.documents import service
from student_assistant.modules.documents.errors import DocumentError
from student_assistant.modules.documents.extraction import extract_upload
from student_assistant.modules.documents.schemas import integer_arg
from student_assistant.modules.documents.summary import build_citations


@pytest.mark.parametrize("size,accepted", [(999, True), (1000, True), (1001, True)])
def test_chunk_size_boundary(size, accepted):
    chunks = service.split_sections([("x" * size, "p1")])
    assert accepted and all(len(text) <= 1000 for text, _ in chunks)
    assert all(set(text) <= {"x"} for text, _ in chunks)
    assert sum(len(text) for text, _ in chunks) >= size


@pytest.mark.parametrize("size", [999, 1000, 1001])
def test_chunk_overlap_boundary(size):
    text = ("word " * (size // 5 + 1))[:size]
    chunks = service.split_sections([(text, None)])
    assert all(len(part) <= 1000 for part, _ in chunks)
    assert set(text.split()).issuperset({word for part, _ in chunks for word in part.split()})


@pytest.mark.parametrize("size,expected", [(8 * 1024 * 1024 - 1, True), (8 * 1024 * 1024, True), (8 * 1024 * 1024 + 1, False)])
def test_upload_size_boundary(size, expected):
    upload = FileStorage(BytesIO(b"a" * size), filename="large.txt")
    if expected:
        sections, partial = extract_upload(upload)
        assert sections[0][0] == "a" * 250_000
        assert partial
    else:
        with pytest.raises(DocumentError) as error:
            extract_upload(upload)
        assert (error.value.status, error.value.code) == (413, "DOCUMENT_TOO_LARGE")


@pytest.mark.parametrize("value,expected", [("0", 0), ("1", 1), ("100", 100)])
def test_pagination_integer_valid_boundaries(value, expected):
    assert integer_arg({"limit": value}, "limit", 50, 0, 100) == expected


@pytest.mark.parametrize("value", ["-1", "101", "1000", "x", "１２"])
def test_pagination_integer_rejects_invalid_boundaries(value):
    with pytest.raises(DocumentError):
        integer_arg({"limit": value}, "limit", 50, 0, 100)


def test_citations_accept_one_and_ten_but_not_zero_or_eleven():
    chunk = SimpleNamespace(id=uuid4(), document_id=uuid4(), content="q" * 301, location_label=None)
    doc = {chunk.document_id: SimpleNamespace(title="doc")}
    for count in (1, 10):
        items = [{"chunk_id": str(chunk.id), "quote": "q"} for _ in range(count)]
        _, citations = build_citations({"summary": "ok", "citations": items}, [chunk], doc)
        assert len(citations) == 1  # repeated evidence is de-duplicated
    for count in (0, 11):
        with pytest.raises(DocumentError):
            build_citations({"summary": "ok", "citations": [{"chunk_id": str(chunk.id), "quote": "q"}] * count}, [chunk], doc)


@pytest.mark.parametrize("length,valid", [(300, True), (301, False)])
def test_quote_length_boundary(length, valid):
    chunk = SimpleNamespace(id=uuid4(), document_id=uuid4(), content="q" * 301, location_label=None)
    response = {"summary": "ok", "citations": [{"chunk_id": str(chunk.id), "quote": "q" * length}]}
    if valid:
        assert len(build_citations(response, [chunk], {chunk.document_id: SimpleNamespace(title="doc")})[1]) == 1
    else:
        with pytest.raises(DocumentError):
            build_citations(response, [chunk], {chunk.document_id: SimpleNamespace(title="doc")})


@pytest.mark.parametrize("indexed,revision,profile,expected", [
    ("INDEXED", "r1", [("text", "p", "m", 3)], True),
    ("INDEXED", "r2", [("text", "p", "m", 3)], False),
    ("INDEXED", "r1", [("text", "p", "m", 4)], False),
    ("PENDING", "r1", [("text", "p", "m", 3)], False),
])
def test_reindex_decision_table(monkeypatch, indexed, revision, profile, expected):
    existing_profile = [("text", "p", "m", 3)]
    monkeypatch.setattr(service.repository, "chunk_profile", lambda document: existing_profile)
    document = SimpleNamespace(index_status=indexed, source_revision=revision)
    metadata = SimpleNamespace(source_revision="r1")
    assert service.same_index(document, metadata, profile) is expected


def test_new_document_never_keeps_generation():
    assert service.same_index(None, SimpleNamespace(source_revision="r1"), []) is False
