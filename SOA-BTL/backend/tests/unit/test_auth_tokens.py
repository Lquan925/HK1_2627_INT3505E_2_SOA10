"""Kiểm tra băm token và chuẩn hóa UpdateConsentRequest không cần database."""

import pytest

from student_assistant.errors import ApiError
from student_assistant.modules.auth.schemas import (
    CATEGORY_PURPOSES,
    DATA_CATEGORIES,
    parse_update_consent,
)
from student_assistant.shared.auth import hash_token


def test_hash_token_is_stable_and_hides_plaintext():
    digest = hash_token("plain-secret-token")
    assert digest == hash_token("plain-secret-token")
    assert digest != "plain-secret-token"
    assert len(digest) == 64
    assert "plain-secret-token" not in digest


def test_hash_token_differs_per_token():
    assert hash_token("token-a") != hash_token("token-b")


def valid_payload(**overrides):
    payload = {
        "data_category": "COURSE_DOCUMENTS",
        "purpose": "KNOWLEDGE_QA",
        "is_granted": True,
        "scope": {"type": "SELECTED_COURSES", "course_ids": ["INT3306"]},
    }
    payload.update(overrides)
    return payload


def test_parse_selected_courses_deduplicates_course_ids():
    parsed = parse_update_consent(
        valid_payload(scope={"type": "SELECTED_COURSES", "course_ids": ["INT3306", "INT3306", "INT2204"]})
    )
    assert parsed["scope_type"] == "SELECTED_COURSES"
    assert parsed["course_ids"] == ["INT3306", "INT2204"]


def test_parse_all_authorized_courses_returns_no_courses():
    parsed = parse_update_consent(
        valid_payload(scope={"type": "ALL_AUTHORIZED_COURSES", "course_ids": []})
    )
    assert parsed["scope_type"] == "ALL_AUTHORIZED_COURSES"
    assert parsed["course_ids"] == []


@pytest.mark.parametrize("missing", ["data_category", "purpose", "is_granted", "scope"])
def test_missing_required_field_is_bad_request(missing):
    payload = valid_payload()
    payload.pop(missing)
    with pytest.raises(ApiError) as error:
        parse_update_consent(payload)
    assert error.value.status_code == 400
    assert error.value.error_code == "BAD_REQUEST"


def test_missing_scope_type_is_bad_request():
    with pytest.raises(ApiError) as error:
        parse_update_consent(valid_payload(scope={"course_ids": ["INT3306"]}))
    assert error.value.status_code == 400


@pytest.mark.parametrize(
    "category,purpose",
    [("QUIZ_SUBMISSIONS", "KNOWLEDGE_QA"), ("GRADE_BOOK", "DOCUMENT_SUMMARY"), ("COURSE_DOCUMENTS", "QUIZ_REVIEW")],
)
def test_purpose_not_allowed_for_category(category, purpose):
    with pytest.raises(ApiError) as error:
        parse_update_consent(valid_payload(data_category=category, purpose=purpose))
    assert error.value.status_code == 422
    assert error.value.error_code == "CONSENT_PURPOSE_NOT_ALLOWED"


def test_selected_courses_requires_at_least_one_course():
    with pytest.raises(ApiError) as error:
        parse_update_consent(valid_payload(scope={"type": "SELECTED_COURSES", "course_ids": []}))
    assert error.value.status_code == 422
    assert error.value.error_code == "CONSENT_SCOPE_INVALID"


def test_all_authorized_courses_rejects_course_ids():
    with pytest.raises(ApiError) as error:
        parse_update_consent(
            valid_payload(scope={"type": "ALL_AUTHORIZED_COURSES", "course_ids": ["INT3306"]})
        )
    assert error.value.status_code == 422
    assert error.value.error_code == "CONSENT_SCOPE_INVALID"


def test_category_purpose_map_matches_database_constraint():
    # Bám đúng ck_data_consents_category_purpose của migration 0001_initial.
    assert set(CATEGORY_PURPOSES) == set(DATA_CATEGORIES)
    assert set(CATEGORY_PURPOSES["COURSE_DOCUMENTS"]) == {
        "KNOWLEDGE_QA",
        "KNOWLEDGE_SEARCH",
        "DOCUMENT_SUMMARY",
        "LEARNING_ANALYSIS",
    }
    assert set(CATEGORY_PURPOSES["QUIZ_SUBMISSIONS"]) == {
        "QUIZ_REVIEW",
        "COMMENT_SUGGESTION",
        "LEARNING_ANALYSIS",
    }
    assert set(CATEGORY_PURPOSES["GRADE_BOOK"]) == {
        "GRADE_PLANNING",
        "LEARNING_ANALYSIS",
        "QUIZ_REVIEW",
        "COMMENT_SUGGESTION",
    }
