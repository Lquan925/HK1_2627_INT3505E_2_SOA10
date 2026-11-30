"""Validate Chat requests and serialize the existing OpenAPI response shapes."""

from datetime import timezone
from uuid import UUID

from .errors import ChatError


MODES = ("GENERAL", "COURSE_CONTEXT", "MULTI_COURSE_SUMMARY")


def invalid(field):
    return ChatError(400, "INVALID_REQUEST", f"Trường {field} không hợp lệ.")


def text(value, field, maximum=255):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or "\x00" in value:
        raise invalid(field)
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise invalid(field) from None
    return value.strip()


def create_session(data):
    if not isinstance(data, dict) or set(data) - {"mode", "course_id", "course_name"}:
        raise invalid("body")
    mode = data.get("mode")
    if mode not in ("GENERAL", "COURSE_CONTEXT"):
        raise invalid("mode")
    course_id, course_name = data.get("course_id"), data.get("course_name")
    if mode == "GENERAL":
        if course_id is not None or course_name is not None:
            raise invalid("course_id/course_name")
    else:
        course_id = text(course_id, "course_id")
        course_name = None if course_name is None else text(course_name, "course_name")
    return {"mode": mode, "course_id": course_id, "course_name": course_name}


def send_message(data):
    if not isinstance(data, dict) or set(data) - {"content", "document_ids"}:
        raise invalid("body")
    values = {"content": text(data.get("content"), "content", 4000)}
    if "document_ids" in data:
        ids = data["document_ids"]
        if not isinstance(ids, list) or not 1 <= len(ids) <= 100:
            raise invalid("document_ids")
        try:
            if any(not isinstance(value, str) for value in ids):
                raise ValueError
            ids = [UUID(value) for value in ids]
        except (ValueError, AttributeError):
            raise invalid("document_ids") from None
        if len(set(ids)) != len(ids):
            raise invalid("document_ids")
        values["document_ids"] = ids
    return values


def pagination(args, *, filters=False):
    allowed = {"limit", "offset", "course_id", "mode"} if filters else {"limit", "offset"}
    if set(args) - allowed or any(len(args.getlist(key)) != 1 for key in args):
        raise invalid("query")
    values = {}
    for key, default, minimum, maximum in (("limit", 50, 1, 100), ("offset", 0, 0, 2_147_483_647)):
        value = args.get(key, str(default))
        if len(value) > 10 or not value.isascii() or not value.isdecimal() or not minimum <= int(value) <= maximum:
            raise invalid(key)
        values[key] = int(value)
    if filters:
        course_id, mode = args.get("course_id"), args.get("mode")
        if mode is not None and mode not in MODES:
            raise invalid("mode")
        values.update(course_id=None if course_id is None else text(course_id, "course_id"), mode=mode)
    return values


def session_id(value):
    try:
        return UUID(value)
    except (ValueError, TypeError, AttributeError):
        raise invalid("session_id") from None


def timestamp(value):
    # SQLite tests return naive datetimes; production PostgreSQL uses timestamptz.
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def session_response(session):
    return {
        "id": str(session.id), "mode": session.mode,
        "course_id": session.course_id, "course_name": session.course_name,
        "created_at": timestamp(session.created_at),
    }


def message_response(message, citations):
    return {
        "id": str(message.id), "role": message.role, "content": message.content,
        "message_type": message.message_type, "answer_status": message.answer_status,
        "has_external_knowledge": message.has_external_knowledge,
        "external_knowledge_note": message.external_knowledge_note,
        "is_partial_content": message.is_partial_content, "coverage_note": message.coverage_note,
        "created_at": timestamp(message.created_at), "citations": citations,
    }
