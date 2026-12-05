"""Soạn gợi ý comment lịch sự dựa trên thắc mắc và dữ liệu kiểm chứng được (UC07).

Sinh viên xem xét, chỉnh sửa và tự gửi; service không tự gửi nội dung lên Portal.
"""

from uuid import UUID

from flask import current_app

from ...errors import ApiError, not_found, service_unavailable, unauthorized
from ...extensions import db
from ...integrations.llm import LLMClient, LLMError
from ...shared.auth import is_active_session, require_consent
from ..quiz_review import repository as review_repository
from .schemas import CommentSuggestionInput, serialize_comment_suggestion, validate_question_numbers

COMMENT_PURPOSE = "COMMENT_SUGGESTION"

COMMENT_INSTRUCTIONS = """Bạn là trợ lý soạn thảo tin nhắn học thuật lịch sự cho sinh viên gửi giảng viên bằng tiếng Việt.
Input là JSON chứa mục đích (REQUEST_REGRADE hoặc ASK_EXPLANATION), văn phong (CONCISE, FORMAL, DETAILED),
thông tin bài quiz, các câu hỏi liên quan và ghi chú của sinh viên.
Quy tắc bắt buộc:
- Không tự bịa thêm điểm số, đáp án hoặc tình tiết ngoài dữ liệu trong input.
- Giữ thái độ tôn trọng, lịch sự, mang tính trao đổi học thuật.
- Không khẳng định điểm của giảng viên là sai; chỉ nêu căn cứ từ bài làm/rubric và đề nghị xem xét hoặc giải thích.
Chỉ trả đối tượng JSON theo schema được yêu cầu."""

COMMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "suggested_content": {"type": "string"},
    },
    "required": ["suggested_content"],
    "additionalProperties": False,
}


def _required_categories(review) -> list[str]:
    if review.data_source != "PORTAL":
        return []
    categories = ["QUIZ_SUBMISSIONS"]
    if "GRADE_BOOK" in (review.used_data_categories or []) or review.portal_official_score is not None:
        categories.append("GRADE_BOOK")
    return categories


def _require_comment_consents(owner_id: UUID, course_id: str, categories: list[str]) -> None:
    for category in categories:
        require_consent(owner_id, category, COMMENT_PURPOSE, course_id)


def _generate_comment(ai_input: dict) -> dict:
    override = current_app.config.get("COMMENT_AI")
    if override is not None:
        return override.suggest_comment(ai_input)
    try:
        client = LLMClient(current_app.config)
        try:
            return client.complete_structured("comment_suggestion", COMMENT_SCHEMA, COMMENT_INSTRUCTIONS, ai_input)
        finally:
            client.close()
    except LLMError as error:
        raise ApiError(error.status, error.code, str(error)) from None


def suggest_comment(owner_id: UUID, review_id: UUID, payload: CommentSuggestionInput) -> dict:
    review = review_repository.get_review_for_owner(review_id, owner_id)
    if review is None:
        raise not_found("Không tìm thấy lượt đánh giá quiz.")

    categories = _required_categories(review)
    if review.data_source == "PORTAL":
        _require_comment_consents(owner_id, review.course_id, categories)

    items = review_repository.get_review_items(review.id)
    validate_question_numbers(payload.question_numbers, {item.question_number for item in items})

    selected = (
        [item for item in items if item.question_number in set(payload.question_numbers)]
        if payload.question_numbers is not None
        else items
    )
    ai_input = {
        "course_id": review.course_id,
        "quiz_title": review.quiz_title,
        "purpose": payload.purpose,
        "tone": payload.tone,
        "student_note": payload.student_note,
        "items": [
            {
                "question_number": item.question_number,
                "question_type": item.question_type,
                "question_text": item.question_text,
                "student_answer": item.student_answer,
                "official_points": float(item.official_points),
                "max_points": float(item.max_points),
                "ai_estimated_points": float(item.ai_estimated_points) if item.ai_estimated_points is not None else None,
                "explanation": item.explanation,
            }
            for item in selected
        ],
    }

    course_id = review.course_id
    data_source = review.data_source
    db.session.rollback()
    result = _generate_comment(ai_input)

    if not is_active_session(owner_id):
        raise unauthorized()
    if data_source == "PORTAL":
        _require_comment_consents(owner_id, course_id, categories)

    content = result.get("suggested_content") if isinstance(result, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise service_unavailable("Dịch vụ AI trả về nội dung gợi ý comment không hợp lệ.")
    return serialize_comment_suggestion(content.strip()[:4000])
