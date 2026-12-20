"""Bộ Unit Test chuẩn (BVA + Decision Table) cho auth, shared, grade_planning, quiz_review, recommendations."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from uuid import uuid4

import pytest

from student_assistant import create_app
from student_assistant.errors import ApiError
from student_assistant.modules.auth.schemas import CATEGORY_PURPOSES, parse_update_consent
from student_assistant.modules.grade_planning.schemas import (
    GradeComponentInput,
    parse_calculate_grade,
    parse_create_grade_goal,
    parse_list_query as parse_grade_list_query,
    parse_uuid as parse_grade_uuid,
)
from student_assistant.modules.grade_planning.service import compute_weighted_average
from student_assistant.modules.comments.schemas import parse_comment_suggestion
from student_assistant.modules.quiz_review.schemas import (
    parse_create_quiz_review,
    parse_list_query as parse_quiz_list_query,
)
from student_assistant.modules.recommendations.schemas import (
    parse_create_analysis,
    parse_list_query as parse_rec_list_query,
)
from student_assistant.shared.auth import read_session_token
from student_assistant.shared.jwt import JwtError, decode, encode, secret_is_usable
from student_assistant.shared.rate_limit import SlidingWindowRateLimiter
from student_assistant.shared.validation import json_object, optional_string_array, require_string


# ---------------------------------------------------------------------------
# 1. BVA: JWT_SECRET length (31, 32, 33 bytes) & exp/iat boundaries
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "secret_len,expected_enabled",
    [
        (31, False),  # strong lower bound (invalid)
        (32, True),   # exact minimum (valid)
        (33, True),   # above minimum (valid)
    ],
)
def test_bva_jwt_secret_length(secret_len, expected_enabled):
    secret = "a" * secret_len
    assert secret_is_usable(secret) is expected_enabled
    exp = datetime.now(timezone.utc) + timedelta(seconds=60)
    if expected_enabled:
        token = encode(uuid4(), exp, secret)
        assert decode(token, secret)["session_id"] is not None
    else:
        with pytest.raises(JwtError):
            encode(uuid4(), exp, secret)


def test_bva_jwt_exp_boundaries():
    secret = "x" * 32
    now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    owner = uuid4()

    # exp = now + 1s (sát hạn -> hợp lệ)
    valid_token = encode(owner, now + timedelta(seconds=1), secret, issued_at=now)
    assert decode(valid_token, secret, now=now)["session_id"] == owner

    # exp == now (đúng hạn -> hết hạn vì exp <= now)
    with pytest.raises(JwtError):
        decode(valid_token, secret, now=now + timedelta(seconds=1))

    # exp < now (quá hạn -> hết hạn)
    with pytest.raises(JwtError):
        decode(valid_token, secret, now=now + timedelta(seconds=2))


@pytest.mark.parametrize("bad_field", ["exp", "iat"])
def test_jwt_rejects_bool_exp_or_iat(bad_field):
    import base64, hashlib, hmac

    secret = "y" * 32
    header = base64.urlsafe_b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode()).rstrip(b"=").decode()
    payload_dict = {
        "iss": "ai-student-assistant",
        "sub": str(uuid4()),
        "iat": 1700000000,
        "exp": 1900000000,
    }
    payload_dict[bad_field] = True
    payload = base64.urlsafe_b64encode(json.dumps(payload_dict).encode()).rstrip(b"=").decode()
    signing = f"{header}.{payload}".encode("ascii")
    sig = base64.urlsafe_b64encode(hmac.new(secret.encode(), signing, hashlib.sha256).digest()).rstrip(b"=").decode()
    with pytest.raises(JwtError):
        decode(f"{header}.{payload}.{sig}", secret)


# ---------------------------------------------------------------------------
# 2. BVA: Rate Limiter thresholds (limit-1, limit, limit+1)
# ---------------------------------------------------------------------------

def test_bva_rate_limiter_thresholds():
    limiter = SlidingWindowRateLimiter()
    limit = 3

    # limit - 1 (2nd request) -> allowed
    r1 = limiter.check(bucket="session_create", subject="ip:127.0.0.1", limit=limit, window_seconds=60)
    r2 = limiter.check(bucket="session_create", subject="ip:127.0.0.1", limit=limit, window_seconds=60)
    assert r1.allowed is True and r1.remaining == 2
    assert r2.allowed is True and r2.remaining == 1

    # limit (3rd request) -> allowed, remaining = 0
    r3 = limiter.check(bucket="session_create", subject="ip:127.0.0.1", limit=limit, window_seconds=60)
    assert r3.allowed is True and r3.remaining == 0

    # limit + 1 (4th request) -> blocked (429)
    r4 = limiter.check(bucket="session_create", subject="ip:127.0.0.1", limit=limit, window_seconds=60)
    assert r4.allowed is False and r4.remaining == 0 and r4.retry_after >= 1


# ---------------------------------------------------------------------------
# 3. BVA: grade_planning (hệ 10, hệ 4, trọng số Decimal)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "max_scale,target_score,expect_ok",
    [
        (0.99, 0.5, False),   # max_scale < 1 -> 422
        (1, 0, True),         # min boundary
        (4, 0, True),         # hệ 4 min
        (4, 4.0, True),       # hệ 4 max
        (4, 4.01, False),     # hệ 4 > max -> 422
        (10, -0.01, False),   # âm -> 422
        (10, 10.0, True),     # hệ 10 max
        (10, 10.01, False),   # hệ 10 > max -> 422
    ],
)
def test_bva_grade_goal_scales_and_targets(max_scale, target_score, expect_ok):
    payload = {
        "course_id": "INT3306",
        "scope_type": "COURSE_FINAL",
        "target_score": target_score,
        "max_scale": max_scale,
        "grading_rule": "WEIGHTED_AVERAGE",
        "data_source": "MANUAL",
    }
    if expect_ok:
        parsed = parse_create_grade_goal(payload)
        assert parsed.target_score == Decimal(str(target_score))
    else:
        with pytest.raises(ApiError) as exc:
            parse_create_grade_goal(payload)
        assert exc.value.status_code == 422
        assert exc.value.error_code == "INVALID_GRADE_SCORE"


@pytest.mark.parametrize(
    "w1,w2,expect_ok",
    [
        (50, 50, True),
        (50, 49.99, False),
        (50, 50.01, False),
        (-0.01, 100.01, False),
        (100.01, -0.01, False),
    ],
)
def test_bva_grade_weights_decimal(w1, w2, expect_ok):
    comps = [
        GradeComponentInput("Q1", Decimal(str(w1)), Decimal("10"), Decimal("8"), True, "MANUAL"),
        GradeComponentInput("Q2", Decimal(str(w2)), Decimal("10"), None, False, "MANUAL"),
    ]
    if expect_ok:
        res = compute_weighted_average(uuid4(), Decimal("8"), Decimal("10"), comps)
        assert res["is_feasible"] is True
    else:
        with pytest.raises(ApiError) as exc:
            compute_weighted_average(uuid4(), Decimal("8"), Decimal("10"), comps)
        assert exc.value.status_code == 422
        assert exc.value.error_code == "INVALID_GRADE_WEIGHTS"


# ---------------------------------------------------------------------------
# 4. Decision Table: Authorization: Bearer vs X-Session-Token
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "auth_header,session_header,expected_token,expected_400",
    [
        (None, None, None, False),                                 # Thiếu cả 2 -> None -> 401 ở require_session
        ("Bearer valid.jwt.tok", None, "valid.jwt.tok", False),    # Chỉ Bearer
        (None, "opaque-session-token", "opaque-session-token", False),  # Chỉ X-Session-Token
        ("Bearer tok1", "tok2", None, True),                       # Cả 2 khác nhau -> 400
        ("Basic abc", "tok2", None, True),                         # Auth sai cú pháp + X-Session-Token -> 400
    ],
)
def test_decision_table_dual_auth_headers(auth_header, session_header, expected_token, expected_400):
    app = create_app({"TESTING": True})
    headers = {}
    if auth_header is not None:
        headers["Authorization"] = auth_header
    if session_header is not None:
        headers["X-Session-Token"] = session_header

    with app.test_request_context("/api/v1/consents", headers=headers):
        if expected_400:
            with pytest.raises(ApiError) as exc:
                read_session_token()
            assert exc.value.status_code == 400
            assert exc.value.details.get("error") == "AMBIGUOUS_SESSION_TOKEN"
        else:
            assert read_session_token() == expected_token


# ---------------------------------------------------------------------------
# 5. Decision Table: Consent Matrix (data_category x purpose x scope_type)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("category,purposes", list(CATEGORY_PURPOSES.items()))
def test_decision_table_valid_consent_matrix(category, purposes):
    for purpose in purposes:
        parsed = parse_update_consent(
            {
                "data_category": category,
                "purpose": purpose,
                "is_granted": True,
                "scope": {"type": "ALL_AUTHORIZED_COURSES"},
            }
        )
        assert parsed["data_category"] == category
        assert parsed["purpose"] == purpose


def test_decision_table_invalid_consent_combinations():
    with pytest.raises(ApiError) as exc:
        parse_update_consent(
            {
                "data_category": "GRADE_BOOK",
                "purpose": "KNOWLEDGE_QA",
                "is_granted": True,
                "scope": {"type": "ALL_AUTHORIZED_COURSES"},
            }
        )
    assert exc.value.status_code == 422


# ---------------------------------------------------------------------------
# 6. Branch Coverage: shared/validation, grade_planning, quiz_review, recommendations
# ---------------------------------------------------------------------------

def test_shared_validation_edge_branches():
    app = create_app({"TESTING": True})
    with app.test_request_context("/test", method="POST", data="not-json", content_type="application/json"):
        with pytest.raises(ApiError) as exc:
            json_object()
        assert exc.value.status_code == 400

    with pytest.raises(ApiError):
        require_string({"x": "abc\x00def"}, "x")
    with pytest.raises(ApiError):
        optional_string_array({"arr": ["ok", "  "]}, "arr")


def test_grade_planning_extra_schema_branches():
    with pytest.raises(ApiError):
        parse_grade_uuid("not-a-uuid")
    with pytest.raises(ApiError):
        parse_grade_list_query({"course_id": "  "})
    with pytest.raises(ApiError):
        parse_grade_list_query({"limit": "101"})
    with pytest.raises(ApiError):
        parse_calculate_grade({"components": ["not-a-dict"]})


def test_quiz_review_and_recommendations_schema_branches():
    c, l, o = parse_quiz_list_query({"course_id": "INT3306", "limit": "10", "offset": "0"})
    assert (c, l, o) == ("INT3306", 10, 0)
    with pytest.raises(ApiError):
        parse_quiz_list_query({"limit": "0"})

    cs = parse_comment_suggestion({"purpose": "REQUEST_REGRADE", "tone": "FORMAL", "question_numbers": [1]})
    assert cs.purpose == "REQUEST_REGRADE"

    rc, rl, ro = parse_rec_list_query({"course_id": "INT3306", "limit": "5", "offset": "0"})
    assert (rc, rl, ro) == ("INT3306", 5, 0)

    with pytest.raises(ApiError):
        parse_create_analysis({"course_id": "INT3306", "evidence": []})
    with pytest.raises(ApiError):
        parse_create_quiz_review({"course_id": "INT3306"})
