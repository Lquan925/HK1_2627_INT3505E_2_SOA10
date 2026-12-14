"""Kiểm tra và tuần tự hóa dữ liệu cho module recommendations (UC10)."""

from dataclasses import dataclass
from datetime import timezone
from decimal import Decimal, InvalidOperation
import math
from uuid import UUID

from ...errors import bad_request, unprocessable
from ...shared.validation import require_enum, require_string, required
from .models import KnowledgeTopic, LearningAnalysis, LearningRecommendation

DATA_SOURCES = ("PORTAL", "MANUAL")


@dataclass(frozen=True)
class LearningEvidenceInput:
    external_quiz_id: str
    question_number: int
    topic_name: str | None
    question_text: str
    student_answer: str
    official_points: Decimal
    max_points: Decimal
    portal_attempt_id: str | None
    data_source: str


@dataclass(frozen=True)
class CreateLearningAnalysisInput:
    course_id: str
    focus_topic: str | None
    evidence: list[LearningEvidenceInput] | None
    document_ids: list[UUID] | None


def _parse_number(value, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise bad_request(f"Trường '{field}' phải là số.", {"invalid_fields": [field]})
    if isinstance(value, float) and not math.isfinite(value):
        raise bad_request(f"Trường '{field}' phải là số hữu hạn.", {"invalid_fields": [field]})
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise bad_request(f"Trường '{field}' không hợp lệ.", {"invalid_fields": [field]}) from exc
    if not parsed.is_finite():
        raise bad_request(f"Trường '{field}' phải là số hữu hạn.", {"invalid_fields": [field]})
    return parsed


def _optional_text(body: dict, field: str, max_length: int = 500) -> str | None:
    value = body.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        raise bad_request(f"Trường '{field}' phải là chuỗi hoặc null.", {"invalid_fields": [field]})
    if "\x00" in value:
        raise bad_request(f"Trường '{field}' chứa ký tự điều khiển không hợp lệ.", {"invalid_fields": [field]})
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > max_length:
        raise bad_request(f"Trường '{field}' vượt quá {max_length} ký tự.", {"invalid_fields": [field]})
    return cleaned


def parse_uuid(raw_id: str, field: str = "analysis_id") -> UUID:
    try:
        return UUID(str(raw_id))
    except (ValueError, TypeError) as exc:
        raise bad_request(f"Tham số '{field}' phải là UUID hợp lệ.", {"invalid_fields": [field]}) from exc


def parse_list_query(args) -> tuple[str | None, int, int]:
    course_id_raw = args.get("course_id")
    course_id: str | None = None
    if course_id_raw is not None:
        if "\x00" in course_id_raw:
            raise bad_request("Tham số 'course_id' chứa ký tự không hợp lệ.", {"invalid_fields": ["course_id"]})
        course_id = course_id_raw.strip()
        if not course_id or len(course_id) > 255:
            raise bad_request("Tham số 'course_id' phải dài từ 1 đến 255 ký tự.", {"invalid_fields": ["course_id"]})
    limit = _parse_int_arg(args.get("limit"), "limit", 50, 1, 100)
    offset = _parse_int_arg(args.get("offset"), "offset", 0, 0, 2_147_483_647)
    return course_id, limit, offset


def _parse_int_arg(raw: str | None, field: str, default: int, minimum: int, maximum: int) -> int:
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise bad_request(f"Tham số '{field}' phải là số nguyên.", {"invalid_fields": [field]}) from exc
    if value < minimum or value > maximum:
        raise bad_request(
            f"Tham số '{field}' phải nằm trong [{minimum}, {maximum}].",
            {"invalid_fields": [field]},
        )
    return value


def parse_create_analysis(body: dict) -> CreateLearningAnalysisInput:
    course_id = require_string(body, "course_id", min_length=1, max_length=255).strip()
    if not course_id:
        raise bad_request("Trường 'course_id' không được trống.", {"invalid_fields": ["course_id"]})
    focus_topic = _optional_text(body, "focus_topic", 500)

    evidence: list[LearningEvidenceInput] | None = None
    if "evidence" in body and body["evidence"] is not None:
        raw_ev = body["evidence"]
        if not isinstance(raw_ev, list) or not 1 <= len(raw_ev) <= 200:
            raise bad_request("Trường 'evidence' phải là mảng từ 1 đến 200 mục.", {"invalid_fields": ["evidence"]})
        evidence = []
        for idx, item in enumerate(raw_ev):
            if not isinstance(item, dict):
                raise bad_request(f"Phần tử evidence[{idx}] phải là object.", {"invalid_fields": [f"evidence[{idx}]"]})
            ext_quiz_id = require_string(item, "external_quiz_id", min_length=1, max_length=255).strip()
            q_text = require_string(item, "question_text", min_length=1).strip()
            if not ext_quiz_id or not q_text:
                raise bad_request(f"Phần tử evidence[{idx}] thiếu định danh câu hỏi.")
            q_num = required(item, "question_number")
            if isinstance(q_num, bool) or not isinstance(q_num, int) or q_num < 1:
                raise bad_request(
                    f"Trường 'evidence[{idx}].question_number' phải là số nguyên >= 1.",
                    {"invalid_fields": [f"evidence[{idx}].question_number"]},
                )
            student_answer = required(item, "student_answer")
            if not isinstance(student_answer, str) or "\x00" in student_answer or len(student_answer) > 16_000:
                raise bad_request(
                    f"Trường 'evidence[{idx}].student_answer' phải là chuỗi hợp lệ tối đa 16000 ký tự.",
                    {"invalid_fields": [f"evidence[{idx}].student_answer"]},
                )
            official_points = _parse_number(required(item, "official_points"), f"evidence[{idx}].official_points")
            max_points = _parse_number(required(item, "max_points"), f"evidence[{idx}].max_points")
            if max_points <= Decimal("0"):
                raise unprocessable(
                    "INVALID_EVIDENCE_SCORE",
                    f"Điểm tối đa của evidence[{idx}] phải lớn hơn 0.",
                    {"invalid_fields": [f"evidence[{idx}].max_points"]},
                )
            if official_points < Decimal("0") or official_points > max_points:
                raise unprocessable(
                    "INVALID_EVIDENCE_SCORE",
                    f"Điểm của evidence[{idx}] phải nằm trong [0, max_points].",
                    {"invalid_fields": [f"evidence[{idx}].official_points"]},
                )
            data_source = "PORTAL" if "data_source" not in item else require_enum(item, "data_source", DATA_SOURCES)
            evidence.append(
                LearningEvidenceInput(
                    external_quiz_id=ext_quiz_id,
                    question_number=q_num,
                    topic_name=_optional_text(item, "topic_name", 255),
                    question_text=q_text,
                    student_answer=student_answer,
                    official_points=official_points,
                    max_points=max_points,
                    portal_attempt_id=_optional_text(item, "portal_attempt_id", 255),
                    data_source=data_source,
                )
            )

    document_ids: list[UUID] | None = None
    if "document_ids" in body and body["document_ids"] is not None:
        raw_ids = body["document_ids"]
        if not isinstance(raw_ids, list) or not 1 <= len(raw_ids) <= 100:
            raise bad_request("Trường 'document_ids' phải là mảng từ 1 đến 100 UUID.", {"invalid_fields": ["document_ids"]})
        parsed_ids: list[UUID] = []
        for raw_id in raw_ids:
            if not isinstance(raw_id, str):
                raise bad_request("Mỗi phần tử trong 'document_ids' phải là chuỗi UUID.", {"invalid_fields": ["document_ids"]})
            uid = parse_uuid(raw_id, "document_ids")
            if uid in parsed_ids:
                raise bad_request("Danh sách 'document_ids' không được trùng lặp.", {"invalid_fields": ["document_ids"]})
            parsed_ids.append(uid)
        document_ids = parsed_ids

    return CreateLearningAnalysisInput(
        course_id=course_id,
        focus_topic=focus_topic,
        evidence=evidence,
        document_ids=document_ids,
    )


def _timestamp(value) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def serialize_recommendation(
    rec: LearningRecommendation,
    topic: KnowledgeTopic,
    *,
    redacted_doc_ids: set[UUID] | None = None,
) -> dict:
    redacted = redacted_doc_ids is not None and rec.related_document_id in redacted_doc_ids
    return {
        "priority_rank": rec.priority_rank,
        "topic_id": str(rec.topic_id),
        "topic_name": topic.name,
        "weakness_reason": rec.weakness_reason,
        "study_advice": rec.study_advice,
        "related_document_id": None if redacted or rec.related_document_id is None else str(rec.related_document_id),
        "related_document_title": None if redacted else rec.related_document_title,
        "observed_evidence": list(rec.observed_evidence),
        "ai_inference": rec.ai_inference,
        "related_document_note": (
            "Tài liệu liên quan đã bị thu hồi quyền truy cập." if redacted else rec.related_document_note
        ),
    }


def serialize_analysis(
    analysis: LearningAnalysis,
    rows: list[tuple[LearningRecommendation, KnowledgeTopic]],
    *,
    redacted_doc_ids: set[UUID] | None = None,
) -> dict:
    return {
        "id": str(analysis.id),
        "course_id": analysis.course_id,
        "has_sufficient_data": analysis.has_sufficient_data,
        "recommendations": [
            serialize_recommendation(rec, topic, redacted_doc_ids=redacted_doc_ids)
            for rec, topic in rows
        ],
        "created_at": _timestamp(analysis.created_at),
        "focus_topic": analysis.focus_topic,
        "data_limitations": analysis.data_limitations,
    }
