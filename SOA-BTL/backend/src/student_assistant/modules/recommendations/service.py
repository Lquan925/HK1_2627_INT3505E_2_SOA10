"""Gợi ý ôn tập từ dữ liệu chi tiết theo chủ đề và tài liệu liên quan (UC10).

Không kết luận điểm yếu chỉ từ điểm tổng; phân biệt dữ liệu thực tế với nhận định AI.
"""

from decimal import Decimal
from uuid import UUID

from flask import current_app
import sqlalchemy as sa

from ...errors import ApiError, forbidden, not_found, service_unavailable, unauthorized, unprocessable
from ...extensions import db
from ...integrations.llm import LLMClient, LLMError
from ...integrations.portal import require_portal_access
from ...shared.auth import has_consent, is_active_session, require_consent
from ..documents.models import Document, DocumentAccess
from ..quiz_review.models import QuizReview, QuizReviewItem
from . import repository
from .models import AnalysisDocument, LearningAnalysis, LearningEvidence, LearningRecommendation
from .schemas import CreateLearningAnalysisInput, LearningEvidenceInput

LEARNING_PURPOSE = "LEARNING_ANALYSIS"

RECOMMENDATION_INSTRUCTIONS = """Bạn là trợ lý phân tích điểm yếu học tập và đề xuất kế hoạch ôn tập bằng tiếng Việt.
Input là JSON gồm course_id, focus_topic, evidence (danh sách câu hỏi/bài làm cụ thể) và authorized_documents.
Quy tắc bắt buộc:
- Chỉ kết luận điểm yếu từ evidence thực tế được cung cấp; không bịa thêm bài thi hoặc điểm số.
- Tách bạch rõ observed_evidence (mảng các chuỗi nêu bằng chứng cụ thể quan sát được từ evidence, ít nhất 1 mục)
  và ai_inference (nhận định suy luận của AI).
- Mỗi gợi ý phải có topic_name, weakness_reason, study_advice, observed_evidence (non-empty array of strings), ai_inference.
- Chỉ gắn related_document_id nếu ID đó có trong danh sách authorized_documents của input; nếu không có tài liệu phù hợp
  thì đặt related_document_id = null và giải thích ngắn trong related_document_note.
- Nếu evidence chỉ đủ phân tích một phần hoặc thiếu tài liệu đối chiếu, đặt has_sufficient_data = false và mô tả rõ
  trong data_limitations.
Chỉ trả đối tượng JSON theo schema được yêu cầu."""

RECOMMENDATION_SCHEMA = {
    "type": "object",
    "properties": {
        "has_sufficient_data": {"type": "boolean"},
        "data_limitations": {"type": ["string", "null"]},
        "recommendations": {
            "type": "array",
            "minItems": 1,
            "maxItems": 10,
            "items": {
                "type": "object",
                "properties": {
                    "priority_rank": {"type": "integer"},
                    "topic_name": {"type": "string"},
                    "weakness_reason": {"type": "string"},
                    "study_advice": {"type": "string"},
                    "observed_evidence": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                    "ai_inference": {"type": "string"},
                    "related_document_id": {"type": ["string", "null"]},
                    "related_document_note": {"type": ["string", "null"]},
                },
                "required": [
                    "priority_rank",
                    "topic_name",
                    "weakness_reason",
                    "study_advice",
                    "observed_evidence",
                    "ai_inference",
                    "related_document_id",
                    "related_document_note",
                ],
                "additionalProperties": False,
            },
        },
    },
    "required": ["has_sufficient_data", "data_limitations", "recommendations"],
    "additionalProperties": False,
}


def _collect_stored_evidence(owner_id: UUID, course_id: str) -> list[LearningEvidenceInput]:
    """Reuse previously persisted quiz items for this owner/course when consent permits."""
    reviews = list(
        db.session.scalars(
            sa.select(QuizReview)
            .where(QuizReview.client_session_id == owner_id, QuizReview.course_id == course_id)
            .order_by(QuizReview.created_at.desc())
            .limit(10)
        ).all()
    )
    if not reviews:
        return []
    portal_quiz_ok = has_consent(owner_id, "QUIZ_SUBMISSIONS", LEARNING_PURPOSE, course_id)
    collected: list[LearningEvidenceInput] = []
    for review in reviews:
        if review.data_source == "PORTAL" and not portal_quiz_ok:
            continue
        items = list(
            db.session.scalars(
                sa.select(QuizReviewItem)
                .where(QuizReviewItem.review_id == review.id)
                .order_by(QuizReviewItem.question_number.asc())
            ).all()
        )
        for item in items:
            collected.append(
                LearningEvidenceInput(
                    external_quiz_id=review.external_quiz_id,
                    question_number=item.question_number,
                    topic_name=None,
                    question_text=item.question_text,
                    student_answer=item.student_answer,
                    official_points=Decimal(item.official_points),
                    max_points=Decimal(item.max_points),
                    portal_attempt_id=review.portal_attempt_id,
                    data_source=review.data_source,
                )
            )
    return collected


def _verify_documents(owner_id: UUID, course_id: str, document_ids: list[UUID] | None) -> dict[UUID, Document]:
    if not document_ids:
        return {}
    require_consent(owner_id, "COURSE_DOCUMENTS", LEARNING_PURPOSE, course_id)
    docs = list(
        db.session.scalars(
            sa.select(Document)
            .join(DocumentAccess, DocumentAccess.document_id == Document.id)
            .where(
                Document.client_session_id == owner_id,
                Document.course_id == course_id,
                Document.id.in_(document_ids),
                DocumentAccess.access_status == "ALLOWED",
            )
        ).all()
    )
    if len(docs) != len(document_ids):
        raise forbidden("Không đủ quyền truy cập một hoặc nhiều tài liệu đã chọn.")
    portal = require_portal_access()
    if portal.can_access_course(owner_id, course_id) is not True:
        raise forbidden("Không có quyền Portal cho môn học này.")
    for doc in docs:
        if portal.can_access_source(owner_id, course_id, doc.external_doc_id) is not True:
            raise forbidden("Không có quyền nguồn Portal cho tài liệu đã chọn.")
    return {doc.id: doc for doc in docs}


def _generate_recommendations(ai_input: dict) -> dict:
    override = current_app.config.get("RECOMMENDATION_AI")
    if override is not None:
        return override.analyze_learning(ai_input)
    try:
        client = LLMClient(current_app.config)
        try:
            return client.complete_structured(
                "learning_analysis", RECOMMENDATION_SCHEMA, RECOMMENDATION_INSTRUCTIONS, ai_input
            )
        finally:
            client.close()
    except LLMError as error:
        raise ApiError(error.status, error.code, str(error)) from None


def create_analysis(owner_id: UUID, payload: CreateLearningAnalysisInput) -> tuple[LearningAnalysis, list[tuple]]:
    if payload.evidence is not None:
        evidence_inputs = payload.evidence
        if any(item.data_source == "PORTAL" for item in evidence_inputs):
            require_consent(owner_id, "QUIZ_SUBMISSIONS", LEARNING_PURPOSE, payload.course_id)
    else:
        evidence_inputs = _collect_stored_evidence(owner_id, payload.course_id)

    if not evidence_inputs:
        raise unprocessable(
            "INSUFFICIENT_LEARNING_DATA",
            "Cần dữ liệu chi tiết từng câu hỏi hoặc bài làm để phân tích điểm yếu; không suy luận chỉ từ điểm tổng.",
        )

    docs_by_id = _verify_documents(owner_id, payload.course_id, payload.document_ids)
    ai_input = {
        "course_id": payload.course_id,
        "focus_topic": payload.focus_topic,
        "evidence": [
            {
                "external_quiz_id": item.external_quiz_id,
                "question_number": item.question_number,
                "topic_name": item.topic_name,
                "question_text": item.question_text,
                "student_answer": item.student_answer,
                "official_points": float(item.official_points),
                "max_points": float(item.max_points),
                "data_source": item.data_source,
            }
            for item in evidence_inputs
        ],
        "authorized_documents": [
            {"id": str(doc.id), "title": doc.title} for doc in docs_by_id.values()
        ],
    }

    db.session.rollback()
    raw_result = _generate_recommendations(ai_input)

    if not is_active_session(owner_id):
        raise unauthorized()
    if any(item.data_source == "PORTAL" for item in evidence_inputs):
        require_consent(owner_id, "QUIZ_SUBMISSIONS", LEARNING_PURPOSE, payload.course_id)
    docs_by_id = _verify_documents(owner_id, payload.course_id, payload.document_ids)

    if (
        not isinstance(raw_result, dict)
        or not isinstance(raw_result.get("has_sufficient_data"), bool)
        or not isinstance(raw_result.get("recommendations"), list)
        or not raw_result["recommendations"]
    ):
        raise service_unavailable("Dịch vụ AI trả về kết quả phân tích học tập không hợp lệ.")

    parsed_recs: list[dict] = []
    topic_names: list[str] = []
    for idx, entry in enumerate(raw_result["recommendations"], start=1):
        if not isinstance(entry, dict):
            raise service_unavailable("Gợi ý ôn tập từ AI không hợp lệ.")
        topic_name = entry.get("topic_name")
        weakness = entry.get("weakness_reason")
        advice = entry.get("study_advice")
        inference = entry.get("ai_inference")
        observed = entry.get("observed_evidence")
        if (
            not isinstance(topic_name, str) or not topic_name.strip()
            or not isinstance(weakness, str) or not weakness.strip()
            or not isinstance(advice, str) or not advice.strip()
            or not isinstance(inference, str) or not inference.strip()
            or not isinstance(observed, list) or not observed
            or not all(isinstance(ev, str) and ev.strip() for ev in observed)
        ):
            raise service_unavailable("Nội dung phân tích và bằng chứng AI không đầy đủ.")

        rel_doc = None
        rel_doc_note = entry.get("related_document_note")
        if isinstance(rel_doc_note, str) and rel_doc_note.strip():
            rel_doc_note = rel_doc_note.strip()[:1000]
        else:
            rel_doc_note = None

        raw_doc_id = entry.get("related_document_id")
        if isinstance(raw_doc_id, str) and raw_doc_id.strip():
            try:
                candidate = UUID(raw_doc_id.strip())
                rel_doc = docs_by_id.get(candidate)
            except ValueError:
                rel_doc = None
        if rel_doc is None and raw_doc_id is not None and rel_doc_note is None:
            rel_doc_note = "Chưa có tài liệu môn học được cấp quyền khớp với chủ đề này."

        clean_topic = topic_name.strip()[:255]
        if clean_topic not in topic_names:
            topic_names.append(clean_topic)
        parsed_recs.append(
            {
                "priority_rank": idx,
                "topic_name": clean_topic,
                "weakness_reason": weakness.strip()[:2000],
                "study_advice": advice.strip()[:2000],
                "observed_evidence": [ev.strip()[:1000] for ev in observed],
                "ai_inference": inference.strip()[:2000],
                "related_document": rel_doc,
                "related_document_note": rel_doc_note,
            }
        )

    has_sufficient_data = raw_result["has_sufficient_data"]
    if not docs_by_id and payload.document_ids is None:
        # Still note if no course documents were attached for reference.
        pass
    data_limitations = raw_result.get("data_limitations")
    if isinstance(data_limitations, str) and data_limitations.strip():
        data_limitations = data_limitations.strip()[:2000]
    else:
        data_limitations = None
    if not has_sufficient_data and data_limitations is None:
        data_limitations = "Dữ liệu chi tiết hiện có chỉ đủ phân tích một phần phạm vi yêu cầu."

    topics_by_name = repository.get_or_create_topics(owner_id, payload.course_id, topic_names)
    analysis = LearningAnalysis(
        client_session_id=owner_id,
        course_id=payload.course_id,
        focus_topic=payload.focus_topic,
        has_sufficient_data=has_sufficient_data,
        data_limitations=data_limitations,
    )
    evidence_rows = [
        LearningEvidence(
            external_quiz_id=item.external_quiz_id,
            portal_attempt_id=item.portal_attempt_id,
            question_number=item.question_number,
            topic_name=item.topic_name,
            question_text=item.question_text,
            student_answer=item.student_answer,
            official_points=item.official_points,
            max_points=item.max_points,
            data_source=item.data_source,
            used_data_categories=["QUIZ_SUBMISSIONS"] if item.data_source == "PORTAL" else [],
        )
        for item in evidence_inputs
    ]
    analysis_docs = [
        AnalysisDocument(document_id=doc.id, source_revision_snapshot=doc.source_revision)
        for doc in docs_by_id.values()
    ]
    recommendation_rows = [
        LearningRecommendation(
            topic_id=topics_by_name[item["topic_name"]].id,
            priority_rank=item["priority_rank"],
            weakness_reason=item["weakness_reason"],
            study_advice=item["study_advice"],
            observed_evidence=item["observed_evidence"],
            ai_inference=item["ai_inference"],
            related_document_id=item["related_document"].id if item["related_document"] else None,
            related_document_title=item["related_document"].title if item["related_document"] else None,
            related_document_note=item["related_document_note"],
        )
        for item in parsed_recs
    ]
    repository.save_analysis(analysis, evidence_rows, analysis_docs, recommendation_rows)
    return analysis, repository.get_recommendations_with_topics(analysis.id)


def _redacted_doc_ids(owner_id: UUID, course_id: str, rows: list[tuple[LearningRecommendation, object]]) -> set[UUID]:
    doc_ids = {rec.related_document_id for rec, _ in rows if rec.related_document_id is not None}
    if not doc_ids:
        return set()
    if not has_consent(owner_id, "COURSE_DOCUMENTS", LEARNING_PURPOSE, course_id):
        return doc_ids
    portal = current_app.config.get("PORTAL_ACCESS")
    if portal is None or portal.can_access_course(owner_id, course_id) is not True:
        return doc_ids
    docs = list(
        db.session.scalars(
            sa.select(Document)
            .join(DocumentAccess, DocumentAccess.document_id == Document.id)
            .where(
                Document.client_session_id == owner_id,
                Document.course_id == course_id,
                Document.id.in_(doc_ids),
                DocumentAccess.access_status == "ALLOWED",
            )
        ).all()
    )
    allowed_ids = {
        doc.id for doc in docs if portal.can_access_source(owner_id, course_id, doc.external_doc_id) is True
    }
    return doc_ids - allowed_ids


def get_analysis(owner_id: UUID, analysis_id: UUID) -> tuple[LearningAnalysis, list[tuple], set[UUID]]:
    analysis = repository.get_analysis_for_owner(analysis_id, owner_id)
    if analysis is None:
        raise not_found("Không tìm thấy kết quả phân tích học tập.")
    evidence_rows = repository.get_evidence_for_analysis(analysis.id)
    if any(ev.data_source == "PORTAL" for ev in evidence_rows):
        require_consent(owner_id, "QUIZ_SUBMISSIONS", LEARNING_PURPOSE, analysis.course_id)
    rows = repository.get_recommendations_with_topics(analysis.id)
    redacted = _redacted_doc_ids(owner_id, analysis.course_id, rows)
    return analysis, rows, redacted


def list_analyses(owner_id: UUID, course_id: str | None, limit: int, offset: int) -> list[tuple[LearningAnalysis, list[tuple], set[UUID]]]:
    analyses = repository.list_analyses(owner_id, course_id)
    visible: list[tuple[LearningAnalysis, list[tuple], set[UUID]]] = []
    for analysis in analyses:
        evidence_rows = repository.get_evidence_for_analysis(analysis.id)
        if any(ev.data_source == "PORTAL" for ev in evidence_rows) and not has_consent(
            owner_id, "QUIZ_SUBMISSIONS", LEARNING_PURPOSE, analysis.course_id
        ):
            continue
        rows = repository.get_recommendations_with_topics(analysis.id)
        redacted = _redacted_doc_ids(owner_id, analysis.course_id, rows)
        visible.append((analysis, rows, redacted))
    return visible[offset : offset + limit]
