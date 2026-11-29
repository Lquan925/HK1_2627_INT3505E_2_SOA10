"""Validate Documents API inputs and serialize database rows."""

from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import UUID

from .errors import DocumentError


DOCUMENT_PURPOSES = {"KNOWLEDGE_QA", "KNOWLEDGE_SEARCH", "DOCUMENT_SUMMARY", "LEARNING_ANALYSIS"}
MAX_TEXT_CHARS = 250_000
MAX_FILE_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class SyncMetadata:
    course_id: str
    external_doc_id: str
    title: str
    purpose: str
    source_url: str | None
    source_revision: str | None


def invalid(field):
    return DocumentError(400, "INVALID_REQUEST", f"Trường {field} không hợp lệ.")


def object_value(value, field="body"):
    if not isinstance(value, dict):
        raise invalid(field)
    return value


def text_value(value, field, maximum):
    if not isinstance(value, str) or not value.strip() or "\x00" in value or len(value) > maximum:
        raise invalid(field)
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise invalid(field) from exc
    return value.strip()


def optional_text(data, field, maximum=255):
    value = data.get(field)
    return None if value is None else text_value(value, field, maximum)


def uuid_value(value, field):
    try:
        return UUID(value)
    except (AttributeError, TypeError, ValueError) as exc:
        raise invalid(field) from exc


def integer_arg(args, name, default, minimum, maximum):
    value = args.get(name, str(default))
    if len(value) > 10 or not value.isascii() or not value.isdecimal():
        raise invalid(name)
    result = int(value)
    if not minimum <= result <= maximum:
        raise invalid(name)
    return result


def document_scope(single, multiple):
    if single is not None and multiple is not None:
        raise invalid("document_id/document_ids")
    if single is not None:
        return [uuid_value(single, "document_id")]
    if multiple is None:
        raise DocumentError(422, "DOCUMENT_SCOPE_REQUIRED", "Cần chỉ định tài liệu đã kiểm tra quyền.")
    if not isinstance(multiple, list) or not 1 <= len(multiple) <= 100:
        raise invalid("document_ids")
    ids = [uuid_value(value, "document_ids") for value in multiple]
    if len(set(ids)) != len(ids):
        raise invalid("document_ids")
    return ids


def sync_metadata(data):
    purpose = text_value(data.get("purpose"), "purpose", 32)
    if purpose not in DOCUMENT_PURPOSES:
        raise invalid("purpose")
    source_url = optional_text(data, "source_url", 2048)
    if source_url:
        try:
            parsed = urlsplit(source_url)
            acceptable = (
                parsed.scheme in {"http", "https"} and parsed.hostname
                and parsed.username is None
                and not any(char.isspace() or ord(char) < 32 or char == "\\" for char in source_url)
            )
        except ValueError as exc:
            raise invalid("source_url") from exc
        if not acceptable:
            raise invalid("source_url")
    return SyncMetadata(
        text_value(data.get("course_id"), "course_id", 255),
        text_value(data.get("external_doc_id"), "external_doc_id", 255),
        text_value(data.get("title"), "title", 512),
        purpose, source_url, optional_text(data, "source_revision"),
    )


def sync_sections(data):
    if ("raw_text" in data) == ("sections" in data):
        raise invalid("raw_text/sections")
    partial = data.get("is_partial_content", False)
    if type(partial) is not bool:
        raise invalid("is_partial_content")
    if "raw_text" in data:
        return [(text_value(data["raw_text"], "raw_text", MAX_TEXT_CHARS), None)], partial
    sections = data["sections"]
    if not isinstance(sections, list) or not 1 <= len(sections) <= 500:
        raise invalid("sections")
    result = []
    total_chars = 0
    for section in sections:
        section = object_value(section, "sections")
        content = text_value(section.get("text"), "sections.text", MAX_TEXT_CHARS)
        total_chars += len(content)
        if total_chars > MAX_TEXT_CHARS:
            raise invalid("sections.text")
        result.append((content, optional_text(section, "location_label")))
    return result, partial


def metadata_response(document):
    return {
        "id": str(document.id),
        "course_id": document.course_id,
        "external_doc_id": document.external_doc_id,
        "title": document.title,
        "index_status": document.index_status,
        "created_at": document.created_at.isoformat(),
        "is_partial_content": document.is_partial_content,
        "source_url": document.source_url,
        "source_revision": document.source_revision,
    }
