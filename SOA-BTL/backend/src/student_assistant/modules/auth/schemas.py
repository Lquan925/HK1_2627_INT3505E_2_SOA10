"""Kiểm tra và chuyển đổi dữ liệu cho phiên Extension và consent (UC02)."""

from .models import ClientSession, DataConsent
from ...errors import unprocessable
from ...shared.validation import optional_string_array, require_bool, require_enum, required

DATA_CATEGORIES = ("COURSE_DOCUMENTS", "QUIZ_SUBMISSIONS", "GRADE_BOOK")

PURPOSES = (
    "KNOWLEDGE_QA",
    "KNOWLEDGE_SEARCH",
    "DOCUMENT_SUMMARY",
    "QUIZ_REVIEW",
    "COMMENT_SUGGESTION",
    "GRADE_PLANNING",
    "LEARNING_ANALYSIS",
)

# Mirror ràng buộc ck_data_consents_category_purpose trong migration 0001_initial.
CATEGORY_PURPOSES = {
    "COURSE_DOCUMENTS": (
        "KNOWLEDGE_QA",
        "KNOWLEDGE_SEARCH",
        "DOCUMENT_SUMMARY",
        "LEARNING_ANALYSIS",
    ),
    "QUIZ_SUBMISSIONS": ("QUIZ_REVIEW", "COMMENT_SUGGESTION", "LEARNING_ANALYSIS"),
    "GRADE_BOOK": (
        "GRADE_PLANNING",
        "LEARNING_ANALYSIS",
        "QUIZ_REVIEW",
        "COMMENT_SUGGESTION",
    ),
}

SCOPE_TYPES = ("SELECTED_COURSES", "ALL_AUTHORIZED_COURSES")


def parse_update_consent(payload: dict) -> dict:
    """Chuẩn hóa UpdateConsentRequest; sai cấu trúc trả 400, sai nghiệp vụ trả 422."""
    data_category = require_enum(payload, "data_category", DATA_CATEGORIES)
    purpose = require_enum(payload, "purpose", PURPOSES)
    is_granted = require_bool(payload, "is_granted")

    if purpose not in CATEGORY_PURPOSES[data_category]:
        raise unprocessable(
            "CONSENT_PURPOSE_NOT_ALLOWED",
            f"Mục đích '{purpose}' không hợp lệ cho dữ liệu '{data_category}'.",
            {"data_category": data_category, "purpose": purpose},
        )

    scope = required(payload, "scope")
    if not isinstance(scope, dict):
        raise unprocessable(
            "CONSENT_SCOPE_INVALID", "Trường 'scope' phải là object.", {"invalid_fields": ["scope"]}
        )

    scope_type = require_enum(scope, "type", SCOPE_TYPES)
    course_ids = optional_string_array(scope, "course_ids")

    if scope_type == "SELECTED_COURSES":
        if not course_ids:
            raise unprocessable(
                "CONSENT_SCOPE_INVALID",
                "SELECTED_COURSES cần ít nhất một course_id.",
                {"invalid_fields": ["scope.course_ids"]},
            )
        course_ids = list(dict.fromkeys(course_ids))
    else:
        if course_ids:
            raise unprocessable(
                "CONSENT_SCOPE_INVALID",
                "ALL_AUTHORIZED_COURSES không nhận course_ids.",
                {"invalid_fields": ["scope.course_ids"]},
            )
        course_ids = []

    return {
        "data_category": data_category,
        "purpose": purpose,
        "is_granted": is_granted,
        "scope_type": scope_type,
        "course_ids": course_ids,
    }


def serialize_session(session: ClientSession, token: str, access_token: str | None = None) -> dict:
    """ClientSessionResponse; token chỉ trả một lần lúc tạo phiên.

    ``access_token`` là JWT Bearer tuỳ chọn; ``session_token`` opaque vẫn được trả
    để client cũ tiếp tục dùng ``X-Session-Token``.
    """
    body = {
        "client_session_id": str(session.id),
        "session_token": token,
        "expires_at": session.expires_at.isoformat(),
    }
    if access_token is not None:
        body["access_token"] = access_token
        body["token_type"] = "Bearer"
    return body


def serialize_access_token(session: ClientSession, access_token: str, expires_at) -> dict:
    """AccessTokenResponse cho luồng làm mới Bearer JWT mà không tạo phiên mới."""
    return {
        "client_session_id": str(session.id),
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_at": expires_at.isoformat(),
    }


def serialize_consent(consent: DataConsent, course_ids: list[str]) -> dict:
    """DataConsent; ALL_AUTHORIZED_COURSES trả mảng rỗng theo schema."""
    return {
        "id": str(consent.id),
        "data_category": consent.data_category,
        "is_granted": consent.is_granted,
        "updated_at": consent.updated_at.isoformat(),
        "purpose": consent.purpose,
        "scope": {
            "type": consent.scope_type,
            "course_ids": list(course_ids) if consent.scope_type == "SELECTED_COURSES" else [],
        },
    }

