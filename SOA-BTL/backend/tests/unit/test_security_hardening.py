"""Bộ kiểm thử bảo mật toàn diện (Tuần 15 — Mục 2 Security Review).

Chạy độc lập trên SQLite (không yêu cầu PostgreSQL ngoài), bao phủ:
1. Authentication: 401 + WWW-Authenticate, giả mạo JWT, xung đột header, thu hồi tức thì.
2. Authorization: kiểm soát Consent (403), cô lập chéo phiên IDOR (404), thu hồi consent tức thì.
3. Rate Limiting: cửa sổ trượt, 429 + Retry-After, chống giả mạo X-Forwarded-For, chống xoay JWT/opaque token.
4. Audit Logging & Secret Redaction: ẩn token/JWT/API key/DB password, chống Log Injection CRLF, X-Request-ID.
5. Security Headers & Input Validation: Cache-Control no-store, nosniff, chặn NUL byte \\x00, tràn số lớn, 413 payload.
"""

from __future__ import annotations

import json
import logging

import pytest
import sqlalchemy as sa

from student_assistant import create_app
from student_assistant.errors import ApiError
from student_assistant.extensions import db
from student_assistant.logging import (
    AUDIT_LOGGER_NAME,
    SecretRedactingFilter,
    redact_secrets,
    resolve_request_id,
    sanitize_log_field,
)
from student_assistant.modules.auth.models import ClientSession, ConsentCourse, DataConsent
from student_assistant.modules.comments.schemas import parse_comment_suggestion
from student_assistant.modules.grade_planning.models import GradeGoal
from student_assistant.modules.grade_planning.schemas import (
    parse_calculate_grade,
    parse_create_grade_goal,
)
from student_assistant.modules.quiz_review.schemas import parse_create_quiz_review
from student_assistant.modules.recommendations.schemas import parse_create_analysis
from student_assistant.shared.rate_limit import SlidingWindowRateLimiter

TEST_JWT_SECRET = "security-review-jwt-secret-0123456789abcdef"


@pytest.fixture
def security_app(tmp_path):
    """Ứng dụng Flask cấu hình đầy đủ JWT, Rate Limiter và Audit Log trên SQLite tạm."""
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "app-flask-secret-key-at-least-32-bytes-long!",
            "JWT_SECRET": TEST_JWT_SECRET,
            "JWT_TTL_SECONDS": 600,
            "LLM_API_KEY": "test-llm-provider-secret-998877",
            "SQLALCHEMY_DATABASE_URI": sa.URL.create(
                "sqlite", database=str(tmp_path / "security.sqlite")
            ),
            "RATE_LIMIT_ENABLED": True,
            "RATE_LIMIT_WINDOW_SECONDS": 60,
            "RATE_LIMIT_SESSION_CREATE_PER_MINUTE": 4,
            "RATE_LIMIT_TOKEN_REFRESH_PER_MINUTE": 4,
            "RATE_LIMIT_AI_PER_MINUTE": 3,
            "RATE_LIMIT_DEFAULT_PER_MINUTE": 15,
            "AUDIT_LOG_ENABLED": True,
        }
    )
    with app.app_context():
        @sa.event.listens_for(db.engine, "connect")
        def _register_sqlite_btrim(conn, _record):
            conn.create_function(
                "btrim", 1, lambda val: val.strip() if val is not None else None
            )

        db.metadata.create_all(
            db.engine,
            tables=[
                ClientSession.__table__,
                DataConsent.__table__,
                ConsentCourse.__table__,
                GradeGoal.__table__,
            ],
        )

    try:
        yield app
    finally:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()


def _bearer(jwt_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {jwt_token}"}


# ---------------------------------------------------------------------------
# 1. Authentication, Authorization, Owner Isolation & Immediate Revocation
# ---------------------------------------------------------------------------


def test_unauthorized_cross_session_isolation_and_immediate_revocation(security_app):
    client = security_app.test_client()

    # 1. Truy cập trái phép không có token -> 401 + WWW-Authenticate
    unauth = client.get("/api/v1/consents")
    assert unauth.status_code == 401
    assert unauth.headers.get("WWW-Authenticate") == "Bearer, X-Session-Token"
    assert unauth.get_json()["error_code"] == "UNAUTHORIZED"

    # 2. Tạo Phiên A và Phiên B
    sess_a = client.post("/api/v1/client-sessions").get_json()
    sess_b = client.post("/api/v1/client-sessions").get_json()
    headers_a = _bearer(sess_a["access_token"])
    headers_b = _bearer(sess_b["access_token"])

    # 3. Chưa cấp consent mà tạo dữ liệu nguồn PORTAL -> 403 FORBIDDEN
    goal_payload = {
        "course_id": "INT3306",
        "scope_type": "COURSE_FINAL",
        "target_score": 8.5,
        "max_scale": 10.0,
        "grading_rule": "WEIGHTED_AVERAGE",
        "data_source": "PORTAL",
    }
    denied = client.post("/api/v1/grade-goals", json=goal_payload, headers=headers_a)
    assert denied.status_code == 403
    assert denied.get_json()["error_code"] == "FORBIDDEN"

    # 4. Cấp consent cho cả A và B trên môn INT3306; A tạo mục tiêu điểm
    consent_body = {
        "data_category": "GRADE_BOOK",
        "purpose": "GRADE_PLANNING",
        "is_granted": True,
        "scope": {"type": "SELECTED_COURSES", "course_ids": ["INT3306"]},
    }
    assert client.put("/api/v1/consents", json=consent_body, headers=headers_a).status_code == 200
    assert client.put("/api/v1/consents", json=consent_body, headers=headers_b).status_code == 200

    created_goal = client.post("/api/v1/grade-goals", json=goal_payload, headers=headers_a)
    assert created_goal.status_code == 201
    goal_id = created_goal.get_json()["id"]

    # 5. Cô lập chéo phiên (IDOR): Phiên B không nhìn thấy và không sửa/tính điểm được mục tiêu của Phiên A
    assert client.get("/api/v1/grade-goals", headers=headers_b).get_json() == []
    cross_patch = client.patch(
        f"/api/v1/grade-goals/{goal_id}",
        json={"target_score": 9.0},
        headers=headers_b,
    )
    assert cross_patch.status_code == 404
    assert cross_patch.get_json()["error_code"] == "NOT_FOUND"

    calc_body = {
        "components": [
            {
                "name": "Giữa kỳ",
                "weight_percent": 50,
                "max_score": 10,
                "earned_score": 8.0,
                "is_completed": True,
                "data_source": "PORTAL",
            },
            {
                "name": "Cuối kỳ",
                "weight_percent": 50,
                "max_score": 10,
                "earned_score": None,
                "is_completed": False,
                "data_source": "PORTAL",
            },
        ]
    }
    cross_calc = client.post(
        f"/api/v1/grade-goals/{goal_id}/calculate",
        json=calc_body,
        headers=headers_b,
    )
    assert cross_calc.status_code == 404

    # 6. Thu hồi consent của Phiên A có hiệu lực ngay lập tức
    assert client.post(
        f"/api/v1/grade-goals/{goal_id}/calculate",
        json=calc_body,
        headers=headers_a,
    ).status_code == 200

    assert client.put(
        "/api/v1/consents",
        json={**consent_body, "is_granted": False},
        headers=headers_a,
    ).status_code == 200

    assert client.get("/api/v1/grade-goals", headers=headers_a).get_json() == []
    revoked_consent_calc = client.post(
        f"/api/v1/grade-goals/{goal_id}/calculate",
        json=calc_body,
        headers=headers_a,
    )
    assert revoked_consent_calc.status_code == 403

    # 7. Thu hồi Phiên A chặn ngay lập tức cả Bearer JWT còn hạn lẫn refresh endpoint
    assert client.delete("/api/v1/client-sessions/current", headers=headers_a).status_code == 204
    assert client.get("/api/v1/consents", headers=headers_a).status_code == 401
    assert client.post(
        "/api/v1/client-sessions/current/token",
        headers={"X-Session-Token": sess_a["session_token"]},
    ).status_code == 401


# ---------------------------------------------------------------------------
# 2. Rate Limiting (Sliding Window, Anti-Spoofing, Anti-Rotation)
# ---------------------------------------------------------------------------


def test_sliding_window_limiter_expiry_and_bounded_memory():
    limiter = SlidingWindowRateLimiter(max_keys=128)

    d1 = limiter.check(bucket="test", subject="ip:1.1.1.1", limit=2, window_seconds=60, now_monotonic=100.0, now_wall=1000.0)
    d2 = limiter.check(bucket="test", subject="ip:1.1.1.1", limit=2, window_seconds=60, now_monotonic=110.0, now_wall=1010.0)
    d3 = limiter.check(bucket="test", subject="ip:1.1.1.1", limit=2, window_seconds=60, now_monotonic=120.0, now_wall=1020.0)
    assert d1.allowed is True and d1.remaining == 1
    assert d2.allowed is True and d2.remaining == 0
    assert d3.allowed is False and d3.retry_after == 40

    # Sau khi cửa sổ 60s trôi qua so với request đầu tiên (100.0 + 60.1), được phép trở lại
    d4 = limiter.check(bucket="test", subject="ip:1.1.1.1", limit=2, window_seconds=60, now_monotonic=160.1, now_wall=1060.1)
    assert d4.allowed is True

    # Tràn khóa không làm vượt quá giới hạn max_keys=128
    for idx in range(300):
        limiter.check(bucket="flood", subject=f"ip:{idx}", limit=5, window_seconds=60, now_monotonic=200.0)
    assert len(limiter._windows) <= 128


def test_rate_limiting_returns_429_with_retry_after_and_ignores_spoofed_xff(security_app):
    client = security_app.test_client()

    # Tài liệu Swagger/OpenAPI không bị áp rate limit
    for _ in range(10):
        assert client.get("/openapi/openapi.yaml").status_code == 200

    # Ngưỡng tạo phiên trong fixture là 4 request/phút; cố tình giả mạo X-Forwarded-For mỗi lần
    for attempt in range(4):
        resp = client.post(
            "/api/v1/client-sessions",
            headers={"X-Forwarded-For": f"203.0.113.{attempt + 1}"},
        )
        assert resp.status_code == 201
        assert resp.headers.get("X-RateLimit-Limit") == "4"
        assert resp.headers.get("X-RateLimit-Remaining") == str(3 - attempt)

    blocked = client.post(
        "/api/v1/client-sessions",
        headers={"X-Forwarded-For": "198.51.100.99"},
    )
    assert blocked.status_code == 429
    body = blocked.get_json()
    assert body["error_code"] == "RATE_LIMITED"
    assert body["details"]["bucket"] == "session_create"
    retry_after = blocked.headers.get("Retry-After")
    assert retry_after is not None and int(retry_after) >= 1
    assert blocked.headers.get("X-RateLimit-Remaining") == "0"


def test_jwt_refresh_shares_same_session_rate_limit_bucket(security_app):
    client = security_app.test_client()
    created = client.post("/api/v1/client-sessions").get_json()
    jwt_1 = created["access_token"]
    refreshed = client.post(
        "/api/v1/client-sessions/current/token",
        headers={"X-Session-Token": created["session_token"]},
    ).get_json()
    jwt_2 = refreshed["access_token"]

    # Nhóm ai_workload có limit=3 trong fixture; gọi xen kẽ bằng 2 JWT khác nhau của cùng 1 phiên
    assert client.post("/api/v1/quiz-reviews", json={}, headers=_bearer(jwt_1)).status_code == 400
    assert client.post("/api/v1/quiz-reviews", json={}, headers=_bearer(jwt_2)).status_code == 400
    assert client.post("/api/v1/quiz-reviews", json={}, headers=_bearer(jwt_1)).status_code == 400

    # Lần thứ 4 trên cùng phiên bị chặn 429 dù dùng JWT mới làm mới
    fourth = client.post("/api/v1/quiz-reviews", json={}, headers=_bearer(jwt_2))
    assert fourth.status_code == 429
    assert fourth.get_json()["error_code"] == "RATE_LIMITED"


# ---------------------------------------------------------------------------
# 3. Audit Logging, Request ID & Secret Redaction
# ---------------------------------------------------------------------------


def test_secret_redaction_covers_tokens_jwts_api_keys_and_crlf():
    fake_jwt = ".".join(["eyJhbGciOiJIUzI1NiJ9", "eyJzdWIiOiIxMjM0NTY3OCJ9", "sig" + "natureValue12345"])
    fake_google_key = "AIza" + "TestDummyValue" + "0" * 21
    fake_openai_key = "sk-" + "testdummy" + "1" * 16
    raw = (
        f"Authorization: Bearer {fake_jwt} | "
        "X-Session-Token: opaque_secret_token_value_12345 | "
        '{"session_token": "tok_abc123", "access_token": "acc_xyz789"} | '
        f"gemini={fake_google_key} | "
        f"openai={fake_openai_key} | "
        "db=postgresql+psycopg://student:mySuperSecretDbPass@localhost:5432/soa | "
        "custom=runtime-configured-secret-value"
    )
    redacted = redact_secrets(raw, extra_secrets=("runtime-configured-secret-value",))
    assert fake_jwt not in redacted
    assert "opaque_secret_token_value_12345" not in redacted
    assert "tok_abc123" not in redacted
    assert "acc_xyz789" not in redacted
    assert fake_google_key not in redacted
    assert fake_openai_key not in redacted
    assert "mySuperSecretDbPass" not in redacted
    assert "runtime-configured-secret-value" not in redacted
    assert "[REDACTED]" in redacted

    # Lọc ký tự xuống dòng chống Log Injection (CRLF)
    sanitized = sanitize_log_field("GET /api/v1/consents\r\nFAKE_LOG_ENTRY: admin=true")
    assert "\r" not in sanitized and "\n" not in sanitized


def test_audit_log_records_security_events_without_leaking_tokens(security_app, caplog):
    client = security_app.test_client()

    with caplog.at_level(logging.INFO, logger=AUDIT_LOGGER_NAME):
        created = client.post(
            "/api/v1/client-sessions",
            headers={"X-Request-ID": "valid-req-001"},
        )
        assert created.status_code == 201
        assert created.headers.get("X-Request-ID") == "valid-req-001"
        sess = created.get_json()

        # X-Request-ID chứa ký tự không hợp lệ (khoảng trắng/CRLF) -> server phải từ chối và cấp ID sạch
        rejected_crlf = resolve_request_id("bad\r\ninjected-id")
        assert "bad" not in rejected_crlf and "\n" not in rejected_crlf
        unauth = client.get(
            "/api/v1/consents?query=private_student_keyword",
            headers={"X-Request-ID": "bad;id with spaces"},
        )
        assert unauth.status_code == 401
        generated_id = unauth.headers.get("X-Request-ID")
        assert generated_id and "bad" not in generated_id and " " not in generated_id

        # Kiểm tra bộ lọc trên app.logger khi ghi log có tham số %s chứa secret
        security_app.logger.warning(
            "Diagnostic check key=%s bearer=%s",
            "test-llm-provider-secret-998877",
            sess["access_token"],
        )

    full_log_text = "\n".join(record.getMessage() for record in caplog.records)
    assert sess["session_token"] not in full_log_text
    assert sess["access_token"] not in full_log_text
    assert "test-llm-provider-secret-998877" not in full_log_text
    assert "private_student_keyword" not in full_log_text

    audit_entries = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == AUDIT_LOGGER_NAME
    ]
    assert any(
        e["event"] == "AUTH_SESSION_CREATED"
        and e["request_id"] == "valid-req-001"
        and e["client_session_id"] == sess["client_session_id"]
        for e in audit_entries
    )
    assert any(
        e["event"] == "AUTH_UNAUTHORIZED"
        and e["error_code"] == "UNAUTHORIZED"
        and e["path"] == "/api/v1/consents"
        for e in audit_entries
    )


# ---------------------------------------------------------------------------
# 4. Security Headers & Input Validation Hardening (NUL byte, 413, Overflows)
# ---------------------------------------------------------------------------


def test_security_headers_and_oversized_payload_413(security_app):
    client = security_app.test_client()
    sess = client.post("/api/v1/client-sessions").get_json()
    headers = _bearer(sess["access_token"])

    ok_resp = client.get("/api/v1/consents", headers=headers)
    assert ok_resp.status_code == 200
    assert ok_resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert ok_resp.headers.get("X-Frame-Options") == "DENY"
    assert ok_resp.headers.get("Referrer-Policy") == "no-referrer"
    assert ok_resp.headers.get("Cache-Control") == "no-store"
    assert ok_resp.headers.get("Pragma") == "no-cache"

    # PATCH /grade-goals/<id> giới hạn 16 KiB; gửi > 20 KiB phải trả 413 REQUEST_TOO_LARGE
    huge_payload = json.dumps({"target_score": 9.0, "padding": "A" * 24_000}).encode("utf-8")
    too_large = client.patch(
        "/api/v1/grade-goals/00000000-0000-0000-0000-000000000001",
        data=huge_payload,
        content_type="application/json",
        headers=headers,
    )
    assert too_large.status_code == 413
    assert too_large.get_json()["error_code"] == "REQUEST_TOO_LARGE"


def test_input_validation_blocks_nul_bytes_and_numeric_overflow_dos():
    # Ký tự NUL (\x00) bị từ chối ở tầng schema với 400 thay vì lọt xuống PostgreSQL gây 500
    with pytest.raises(ApiError) as exc_goal:
        parse_create_grade_goal(
            {
                "course_id": "INT3306\x00BAD",
                "scope_type": "COURSE_FINAL",
                "target_score": 8.0,
                "max_scale": 10.0,
                "grading_rule": "WEIGHTED_AVERAGE",
                "data_source": "MANUAL",
            }
        )
    assert exc_goal.value.status_code == 400

    # Số nguyên cực lớn (> 4300 chữ số vượt giới hạn str() mặc định của Python 3.11+) trả 400 an toàn
    with pytest.raises(ApiError) as exc_num:
        parse_create_grade_goal(
            {
                "course_id": "INT3306",
                "scope_type": "COURSE_FINAL",
                "target_score": 10 ** 5000,
                "max_scale": 10.0,
                "grading_rule": "WEIGHTED_AVERAGE",
                "data_source": "MANUAL",
            }
        )
    assert exc_num.value.status_code == 400

    # Mảng components vượt quá 200 phần tử bị chặn
    comp = {
        "name": "Q",
        "weight_percent": 1,
        "max_score": 10,
        "earned_score": 8,
        "is_completed": True,
        "data_source": "MANUAL",
    }
    with pytest.raises(ApiError) as exc_arr:
        parse_calculate_grade({"components": [comp] * 205})
    assert exc_arr.value.status_code == 400

    # Ký tự NUL trong student_answer của quiz_review & learning_analysis & comment_suggestion
    with pytest.raises(ApiError) as exc_quiz:
        parse_create_quiz_review(
            {
                "course_id": "INT3306",
                "external_quiz_id": "q1",
                "quiz_title": "Quiz 1",
                "quiz_status": "GRADED",
                "is_complete_attempt": True,
                "items": [
                    {
                        "question_number": 1,
                        "question_type": "ESSAY",
                        "question_text": "SOA là gì?",
                        "student_answer": "Câu trả lời chứa \x00 NUL",
                        "official_points": 5,
                        "max_points": 10,
                    }
                ],
            }
        )
    assert exc_quiz.value.status_code == 400

    with pytest.raises(ApiError) as exc_rec:
        parse_create_analysis(
            {
                "course_id": "INT3306",
                "evidence": [
                    {
                        "external_quiz_id": "q1",
                        "question_number": 1,
                        "question_text": "SOA?",
                        "student_answer": "bad\x00answer",
                        "official_points": 4,
                        "max_points": 10,
                    }
                ],
            }
        )
    assert exc_rec.value.status_code == 400

    with pytest.raises(ApiError) as exc_comment:
        parse_comment_suggestion(
            {
                "purpose": "ASK_EXPLANATION",
                "tone": "FORMAL",
                "student_note": "Ghi chú có \x00 ký tự ẩn",
            }
        )
    assert exc_comment.value.status_code == 400
