"""Kịch bản Demo Bảo mật tái hiện trực tiếp (Tuần 15 — Mục 2 Security Review).

Chạy kiểm chứng trực tiếp 6 kịch bản bảo mật cốt lõi của AI Student Assistant API:
1. Truy cập trái phép (401), giả mạo chữ ký Bearer JWT (401) & xung đột header (400).
2. Kiểm soát Consent (403) và cô lập dữ liệu chéo phiên Owner Isolation (404).
3. Thu hồi Consent có hiệu lực tức thì (200 -> thu hồi -> ẩn danh sách & chặn 403 ngay).
4. Thu hồi Phiên / Bearer JWT có hiệu lực tức thì (204 -> chặn ngay cả JWT còn hạn 15 phút).
5. Chặn Input độc hại (ký tự NUL \\x00 -> 400), Payload quá lớn (413) & kiểm tra Security Headers.
6. Giới hạn tần suất Rate Limiting (429 RATE_LIMITED kèm header Retry-After chuẩn OpenAPI).

Cách chạy:
- Chế độ gọi server HTTP đang chạy (Docker / Waitress / Flask, không cần thư viện ngoài):
    python scripts/demo_security.py --base-url http://127.0.0.1:8000
- Chế độ tự khởi tạo Flask app nội bộ trên SQLite (không cần chạy server hay PostgreSQL):
    python scripts/demo_security.py --in-process
- Xuất bằng chứng JSON (đã tự động ẩn toàn bộ token):
    python scripts/demo_security.py --base-url http://127.0.0.1:8000 --json-out docs/test-results/security-demo-evidence.json
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import sys
import tempfile
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4


@dataclass
class DemoResponse:
    status: int
    headers: dict[str, str]
    body: object

    def header(self, name: str) -> str | None:
        target = name.lower()
        for key, value in self.headers.items():
            if key.lower() == target:
                return value
        return None


TransportFn = Callable[[str, str, object | None, dict[str, str] | None], DemoResponse]

SENSITIVE_KEYS = frozenset({"session_token", "access_token", "refresh_token"})


def _redact_obj(value: object) -> object:
    """Ẩn mọi trường chứa token trước khi in ra màn hình hoặc ghi file bằng chứng."""
    if isinstance(value, dict):
        return {
            key: ("[REDACTED]" if key in SENSITIVE_KEYS and item else _redact_obj(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_obj(item) for item in value]
    return value


def _redact_headers(headers: dict[str, str] | None) -> dict[str, str]:
    if not headers:
        return {}
    cleaned: dict[str, str] = {}
    for key, value in headers.items():
        if key.lower() in ("authorization", "x-session-token"):
            prefix = "Bearer " if value.lower().startswith("bearer ") else ""
            cleaned[key] = f"{prefix}[REDACTED]"
        else:
            cleaned[key] = value
    return cleaned


def make_http_transport(base_url: str, timeout: float = 10.0) -> TransportFn:
    """Transport gọi trực tiếp tới HTTP server thật qua urllib chuẩn."""
    root = base_url.rstrip("/")

    def send(
        method: str,
        path: str,
        payload: object | None = None,
        headers: dict[str, str] | None = None,
    ) -> DemoResponse:
        req_headers = {"Accept": "application/json", **(headers or {})}
        raw_data: bytes | None = None
        if isinstance(payload, bytes):
            raw_data = payload
            req_headers.setdefault("Content-Type", "application/json")
        elif payload is not None:
            raw_data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")

        req = Request(f"{root}{path}", data=raw_data, headers=req_headers, method=method)
        try:
            resp = urlopen(req, timeout=timeout)
        except HTTPError as err:
            resp = err
        except URLError as err:
            raise SystemExit(
                f"[LỖI KẾT NỐI] Không gọi được {root}{path}: {err}. "
                "Hãy bật server backend hoặc dùng cờ --in-process."
            ) from None

        with resp:
            raw = resp.read()
            resp_headers = {k: v for k, v in resp.headers.items()}
            content_type = (resp.headers.get("Content-Type") or "").lower()
            parsed: object = None
            if raw and "application/json" in content_type:
                parsed = json.loads(raw.decode("utf-8"))
            elif raw:
                parsed = raw.decode("utf-8", errors="replace")[:300]
            return DemoResponse(status=int(resp.code), headers=resp_headers, body=parsed)

    return send


def _ensure_backend_on_path() -> None:
    parent_dir = Path(__file__).resolve().parents[1]
    candidates = [
        parent_dir / "src",
        parent_dir / "backend" / "src",
        Path("/app/backend/src"),
        Path.cwd() / "backend" / "src",
        Path.cwd() / "src",
    ]
    for candidate in candidates:
        if (candidate / "student_assistant").is_dir():
            path_str = str(candidate)
            if path_str not in sys.path:
                sys.path.insert(0, path_str)
            return


def run_in_process_demo(rate_limit_cap: int, skip_rate_limit: bool) -> list[dict]:
    """Khởi tạo Flask app cô lập trên SQLite tạm để chạy trọn kịch bản không cần server ngoài."""
    _ensure_backend_on_path()
    import sqlalchemy as sa
    from student_assistant import create_app
    from student_assistant.extensions import db
    from student_assistant.modules.auth.models import ClientSession, ConsentCourse, DataConsent
    from student_assistant.modules.grade_planning.models import GradeGoal

    with tempfile.TemporaryDirectory(prefix="soa_sec_demo_") as tmp_dir:
        db_path = Path(tmp_dir) / "security_demo.sqlite"
        app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": sa.URL.create("sqlite", database=str(db_path)),
                "JWT_SECRET": "demo-security-jwt-secret-key-at-least-32-bytes!",
                "JWT_TTL_SECONDS": 900,
                "RATE_LIMIT_ENABLED": True,
                "RATE_LIMIT_SESSION_CREATE_PER_MINUTE": min(rate_limit_cap, 5),
                "AUDIT_LOG_ENABLED": False,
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

        client = app.test_client()

        def send(
            method: str,
            path: str,
            payload: object | None = None,
            headers: dict[str, str] | None = None,
        ) -> DemoResponse:
            req_headers = {"Accept": "application/json", **(headers or {})}
            kwargs: dict = {"headers": req_headers}
            if isinstance(payload, bytes):
                req_headers.setdefault("Content-Type", "application/json")
                kwargs["data"] = payload
            elif payload is not None:
                kwargs["json"] = payload
            resp = client.open(path, method=method, **kwargs)
            resp_headers = {k: v for k, v in resp.headers.items()}
            parsed = resp.get_json(silent=True) if resp.is_json else None
            return DemoResponse(status=int(resp.status_code), headers=resp_headers, body=parsed)

        try:
            return execute_security_scenarios(
                send,
                rate_limit_max_attempts=10,
                skip_rate_limit=skip_rate_limit,
            )
        finally:
            with app.app_context():
                db.session.remove()
                db.engine.dispose()


def _auth_header(session_body: dict, prefer_bearer: bool = True) -> dict[str, str]:
    if prefer_bearer and isinstance(session_body.get("access_token"), str):
        return {"Authorization": f"Bearer {session_body['access_token']}"}
    return {"X-Session-Token": str(session_body["session_token"])}


def execute_security_scenarios(
    send: TransportFn,
    *,
    rate_limit_max_attempts: int = 30,
    skip_rate_limit: bool = False,
) -> list[dict]:
    """Thực thi tuần tự 6 kịch bản bảo mật và trả về nhật ký bằng chứng đã ẩn token."""
    evidence: list[dict] = []

    def step(
        scenario: str,
        title: str,
        method: str,
        path: str,
        expected_statuses: tuple[int, ...],
        *,
        payload: object | None = None,
        headers: dict[str, str] | None = None,
        check: Callable[[DemoResponse], str | None] | None = None,
    ) -> DemoResponse:
        resp = send(method, path, payload, headers)
        if resp.status not in expected_statuses:
            raise AssertionError(
                f"[{scenario}] THẤT BẠI ở bước '{title}' ({method} {path}): "
                f"kỳ vọng HTTP {expected_statuses}, nhận được {resp.status} — body={_redact_obj(resp.body)}"
            )
        note = check(resp) if check is not None else None
        interesting_headers = {
            name: resp.header(name)
            for name in (
                "WWW-Authenticate",
                "Cache-Control",
                "X-Content-Type-Options",
                "X-Frame-Options",
                "X-Request-ID",
                "X-RateLimit-Limit",
                "X-RateLimit-Remaining",
                "Retry-After",
            )
            if resp.header(name) is not None
        }
        record = {
            "scenario": scenario,
            "step": title,
            "method": method,
            "path": path,
            "request_headers": _redact_headers(headers),
            "status": resp.status,
            "response_headers": interesting_headers,
            "response": _redact_obj(resp.body),
            "verified": note or "OK",
        }
        evidence.append(record)
        print(f"  [PASS] {title}: {method} {path} -> HTTP {resp.status} ({record['verified']})")
        return resp

    # ------------------------------------------------------------------
    # KỊCH BẢN 1: Xác thực (401 Unauthorized, giả mạo JWT & xung đột header)
    # ------------------------------------------------------------------
    print("\n=== Kịch bản 1: Kiểm tra Xác thực (401 Unauthorized & JWT Integrity) ===")
    step(
        "1_AUTHENTICATION",
        "Truy cập không gửi token bị chặn 401 kèm WWW-Authenticate",
        "GET",
        "/api/v1/consents",
        (401,),
        check=lambda r: f"error_code={r.body['error_code']}, WWW-Authenticate={r.header('WWW-Authenticate')}",
    )

    session_a_resp = step(
        "1_AUTHENTICATION",
        "Khởi tạo Phiên A ẩn danh (nhận opaque token + Bearer JWT nếu bật)",
        "POST",
        "/api/v1/client-sessions",
        (201,),
        check=lambda r: (
            f"client_session_id={r.body['client_session_id']}, "
            f"bearer_issued={'access_token' in r.body}"
        ),
    )
    session_a = session_a_resp.body
    assert isinstance(session_a, dict)

    if isinstance(session_a.get("access_token"), str):
        header_part, payload_part, _ = session_a["access_token"].split(".")
        forged_jwt = f"{header_part}.{payload_part}.forgedSignatureDeadBeef"
    else:
        forged_jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIwMDAwMDAwMC0wMDAwLTAwMDAtMDAwMC0wMDAwMDAwMDAwMDAifQ.forged"

    step(
        "1_AUTHENTICATION",
        "Giả mạo chữ ký Bearer JWT bị từ chối 401",
        "GET",
        "/api/v1/consents",
        (401,),
        headers={"Authorization": f"Bearer {forged_jwt}"},
        check=lambda r: f"error_code={r.body['error_code']}",
    )

    step(
        "1_AUTHENTICATION",
        "Gửi đồng thời Bearer và X-Session-Token khác nhau bị từ chối 400",
        "GET",
        "/api/v1/consents",
        (400,),
        headers={
            "Authorization": f"Bearer {forged_jwt}",
            "X-Session-Token": str(session_a["session_token"]),
        },
        check=lambda r: f"details={r.body.get('details')}",
    )

    # ------------------------------------------------------------------
    # KỊCH BẢN 2: Phân quyền Consent (403) & Cô lập dữ liệu chéo phiên (404)
    # ------------------------------------------------------------------
    print("\n=== Kịch bản 2: Kiểm soát Consent (403) & Cô lập dữ liệu chéo phiên (404) ===")
    portal_goal_payload = {
        "course_id": "INT3306",
        "scope_type": "COURSE_FINAL",
        "target_score": 8.5,
        "max_scale": 10.0,
        "grading_rule": "WEIGHTED_AVERAGE",
        "data_source": "PORTAL",
    }
    step(
        "2_AUTHORIZATION_ISOLATION",
        "Phiên A tạo mục tiêu điểm nguồn PORTAL khi chưa cấp consent -> 403",
        "POST",
        "/api/v1/grade-goals",
        (403,),
        payload=portal_goal_payload,
        headers=_auth_header(session_a),
        check=lambda r: f"error_code={r.body['error_code']}",
    )

    grade_consent_payload = {
        "data_category": "GRADE_BOOK",
        "purpose": "GRADE_PLANNING",
        "is_granted": True,
        "scope": {"type": "SELECTED_COURSES", "course_ids": ["INT3306"]},
    }
    step(
        "2_AUTHORIZATION_ISOLATION",
        "Phiên A cấp consent (GRADE_BOOK, GRADE_PLANNING) cho môn INT3306",
        "PUT",
        "/api/v1/consents",
        (200,),
        payload=grade_consent_payload,
        headers=_auth_header(session_a),
        check=lambda r: f"is_granted={r.body['is_granted']}",
    )

    goal_a_resp = step(
        "2_AUTHORIZATION_ISOLATION",
        "Phiên A tạo mục tiêu điểm nguồn PORTAL sau khi có consent -> 201",
        "POST",
        "/api/v1/grade-goals",
        (201,),
        payload=portal_goal_payload,
        headers=_auth_header(session_a),
        check=lambda r: f"goal_id={r.body['id']}",
    )
    goal_a_id = goal_a_resp.body["id"]

    session_b_resp = step(
        "2_AUTHORIZATION_ISOLATION",
        "Khởi tạo Phiên B độc lập để kiểm thử truy cập chéo phiên (IDOR)",
        "POST",
        "/api/v1/client-sessions",
        (201,),
        check=lambda r: f"client_session_id={r.body['client_session_id']}",
    )
    session_b = session_b_resp.body
    assert isinstance(session_b, dict)

    step(
        "2_AUTHORIZATION_ISOLATION",
        "Phiên B tự cấp consent INT3306 cho riêng mình",
        "PUT",
        "/api/v1/consents",
        (200,),
        payload=grade_consent_payload,
        headers=_auth_header(session_b),
        check=lambda r: f"is_granted={r.body['is_granted']}",
    )

    step(
        "2_AUTHORIZATION_ISOLATION",
        "Phiên B cố sửa mục tiêu điểm của Phiên A -> bị chặn 404 (không lộ sự tồn tại)",
        "PATCH",
        f"/api/v1/grade-goals/{goal_a_id}",
        (403, 404),
        payload={"target_score": 9.5},
        headers=_auth_header(session_b),
        check=lambda r: f"error_code={r.body['error_code']}",
    )

    calc_payload = {
        "components": [
            {
                "name": "Giữa kỳ",
                "weight_percent": 40,
                "max_score": 10,
                "earned_score": 8.0,
                "is_completed": True,
                "data_source": "PORTAL",
            },
            {
                "name": "Cuối kỳ",
                "weight_percent": 60,
                "max_score": 10,
                "earned_score": None,
                "is_completed": False,
                "data_source": "PORTAL",
            },
        ]
    }
    step(
        "2_AUTHORIZATION_ISOLATION",
        "Phiên B cố gọi tính điểm trên goal_id của Phiên A -> bị chặn 404",
        "POST",
        f"/api/v1/grade-goals/{goal_a_id}/calculate",
        (403, 404),
        payload=calc_payload,
        headers=_auth_header(session_b),
        check=lambda r: f"error_code={r.body['error_code']}",
    )

    # ------------------------------------------------------------------
    # KỊCH BẢN 3: Thu hồi Consent có hiệu lực ngay lập tức
    # ------------------------------------------------------------------
    print("\n=== Kịch bản 3: Thu hồi Consent có hiệu lực ngay lập tức ===")
    step(
        "3_CONSENT_REVOCATION",
        "Phiên A tính điểm thành công khi consent đang có hiệu lực -> 200",
        "POST",
        f"/api/v1/grade-goals/{goal_a_id}/calculate",
        (200,),
        payload=calc_payload,
        headers=_auth_header(session_a),
        check=lambda r: f"required_avg={r.body['required_avg_remaining_score']}",
    )

    step(
        "3_CONSENT_REVOCATION",
        "Phiên A thu hồi consent (is_granted=false) -> 200",
        "PUT",
        "/api/v1/consents",
        (200,),
        payload={**grade_consent_payload, "is_granted": False},
        headers=_auth_header(session_a),
        check=lambda r: f"is_granted={r.body['is_granted']}",
    )

    def _assert_empty_list(resp: DemoResponse) -> str:
        if resp.body != []:
            raise AssertionError(f"Dữ liệu PORTAL chưa bị ẩn sau khi thu hồi consent: {resp.body}")
        return "visible_portal_goals=0"

    step(
        "3_CONSENT_REVOCATION",
        "Danh sách mục tiêu điểm lập tức ẩn bản ghi nguồn PORTAL",
        "GET",
        "/api/v1/grade-goals",
        (200,),
        headers=_auth_header(session_a),
        check=_assert_empty_list,
    )

    step(
        "3_CONSENT_REVOCATION",
        "Gọi lại tính điểm trên mục tiêu PORTAL lập tức bị chặn 403 FORBIDDEN",
        "POST",
        f"/api/v1/grade-goals/{goal_a_id}/calculate",
        (403,),
        payload=calc_payload,
        headers=_auth_header(session_a),
        check=lambda r: f"error_code={r.body['error_code']}",
    )

    # ------------------------------------------------------------------
    # KỊCH BẢN 4: Thu hồi Phiên / Bearer JWT có hiệu lực ngay lập tức
    # ------------------------------------------------------------------
    print("\n=== Kịch bản 4: Thu hồi Phiên chặn tức thì cả Bearer JWT còn hạn ===")
    active_jwt = session_a.get("access_token")
    if isinstance(active_jwt, str):
        refreshed = step(
            "4_JWT_SESSION_REVOCATION",
            "Làm mới Bearer JWT ngắn hạn qua X-Session-Token -> 200",
            "POST",
            "/api/v1/client-sessions/current/token",
            (200,),
            headers={"X-Session-Token": str(session_a["session_token"])},
            check=lambda r: f"token_type={r.body['token_type']}",
        )
        active_jwt = refreshed.body["access_token"]

    step(
        "4_JWT_SESSION_REVOCATION",
        "Thu hồi Phiên A (DELETE /api/v1/client-sessions/current) -> 204",
        "DELETE",
        "/api/v1/client-sessions/current",
        (204,),
        headers=_auth_header(session_a),
    )

    if isinstance(active_jwt, str):
        step(
            "4_JWT_SESSION_REVOCATION",
            "Bearer JWT vừa cấp (còn hạn 15 phút) lập tức bị chặn 401 sau khi thu hồi phiên",
            "GET",
            "/api/v1/consents",
            (401,),
            headers={"Authorization": f"Bearer {active_jwt}"},
            check=lambda r: f"error_code={r.body['error_code']}",
        )

    step(
        "4_JWT_SESSION_REVOCATION",
        "Opaque X-Session-Token của Phiên A cũng bị chặn 401 khi xin refresh lại JWT",
        "POST",
        "/api/v1/client-sessions/current/token",
        (401,),
        headers={"X-Session-Token": str(session_a["session_token"])},
        check=lambda r: f"error_code={r.body['error_code']}",
    )

    # ------------------------------------------------------------------
    # KỊCH BẢN 5: Input Validation (NUL byte \x00, Payload 413) & Security Headers
    # ------------------------------------------------------------------
    print("\n=== Kịch bản 5: Chặn Input độc hại (400 / 413) & Kiểm tra Security Headers ===")
    def _verify_headers(resp: DemoResponse) -> str:
        required_headers = {
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
        }
        for h_name, expected_val in required_headers.items():
            actual_val = resp.header(h_name)
            if actual_val != expected_val:
                raise AssertionError(f"Thiếu hoặc sai header {h_name}: {actual_val!r} != {expected_val!r}")
        if not resp.header("X-Request-ID"):
            raise AssertionError("Thiếu header X-Request-ID")
        return "nosniff + DENY + no-store + X-Request-ID đầy đủ"

    step(
        "5_VALIDATION_HEADERS",
        "Kiểm tra đầy đủ HTTP Security Headers & Cache-Control: no-store trên Phiên B",
        "GET",
        "/api/v1/consents",
        (200,),
        headers=_auth_header(session_b),
        check=_verify_headers,
    )

    step(
        "5_VALIDATION_HEADERS",
        "Chặn ký tự NUL (\\x00) trong dữ liệu đầu vào trước khi chạm PostgreSQL -> 400",
        "POST",
        "/api/v1/grade-goals",
        (400,),
        payload={**portal_goal_payload, "course_id": "INT3306\x00INJECT", "data_source": "MANUAL"},
        headers=_auth_header(session_b),
        check=lambda r: f"error_code={r.body['error_code']}",
    )

    oversized_bytes = json.dumps(
        {
            "data_category": "GRADE_BOOK",
            "purpose": "GRADE_PLANNING",
            "is_granted": True,
            "scope": {"type": "SELECTED_COURSES", "course_ids": ["X" * 200] * 400},
        }
    ).encode("utf-8")
    step(
        "5_VALIDATION_HEADERS",
        f"Chặn JSON payload quá lớn ({len(oversized_bytes)} bytes > 64 KiB) -> 413 REQUEST_TOO_LARGE",
        "PUT",
        "/api/v1/consents",
        (413,),
        payload=oversized_bytes,
        headers=_auth_header(session_b),
        check=lambda r: f"error_code={r.body['error_code']}",
    )

    # Dọn Phiên B trước khi test Rate Limiting.
    step(
        "5_VALIDATION_HEADERS",
        "Thu hồi Phiên B để dọn dữ liệu phiên demo",
        "DELETE",
        "/api/v1/client-sessions/current",
        (204,),
        headers=_auth_header(session_b),
    )

    # ------------------------------------------------------------------
    # KỊCH BẢN 6: Rate Limiting (429 RATE_LIMITED + Retry-After)
    # ------------------------------------------------------------------
    if not skip_rate_limit:
        print("\n=== Kịch bản 6: Kiểm chứng Rate Limiting (429 RATE_LIMITED + Retry-After) ===")
        hit_429: DemoResponse | None = None
        attempts = 0
        for _ in range(rate_limit_max_attempts):
            attempts += 1
            probe = send("POST", "/api/v1/client-sessions", None, {"X-Request-ID": f"rl-demo-{uuid4().hex[:12]}"})
            if probe.status == 201 and isinstance(probe.body, dict):
                # Thu hồi ngay phiên tạm để giữ sạch bảng client_sessions.
                send("DELETE", "/api/v1/client-sessions/current", None, _auth_header(probe.body))
                continue
            if probe.status == 429:
                hit_429 = probe
                break
            raise AssertionError(f"Phản hồi bất thường khi kiểm tra rate limit: HTTP {probe.status} {probe.body}")

        if hit_429 is None:
            raise AssertionError(
                f"Đã gửi {attempts} request tạo phiên liên tiếp nhưng chưa chạm ngưỡng 429 "
                "(kiểm tra biến RATE_LIMIT_ENABLED trên server)."
            )
        retry_after = hit_429.header("Retry-After")
        if retry_after is None or not retry_after.isdigit() or int(retry_after) < 1:
            raise AssertionError(f"Phản hồi 429 thiếu header Retry-After hợp lệ: {hit_429.headers}")
        if not isinstance(hit_429.body, dict) or hit_429.body.get("error_code") != "RATE_LIMITED":
            raise AssertionError(f"Body 429 không khớp ErrorResponse RATE_LIMITED: {hit_429.body}")

        record_429 = {
            "scenario": "6_RATE_LIMITING",
            "step": f"Kích hoạt giới hạn tạo phiên sau {attempts} request liên tiếp",
            "method": "POST",
            "path": "/api/v1/client-sessions",
            "request_headers": {},
            "status": 429,
            "response_headers": {
                "Retry-After": retry_after,
                "X-RateLimit-Limit": hit_429.header("X-RateLimit-Limit"),
                "X-RateLimit-Remaining": hit_429.header("X-RateLimit-Remaining"),
            },
            "response": _redact_obj(hit_429.body),
            "verified": f"error_code=RATE_LIMITED, Retry-After={retry_after}s",
        }
        evidence.append(record_429)
        print(
            f"  [PASS] Chặn vượt ngưỡng tạo phiên ở lượt #{attempts}: "
            f"POST /api/v1/client-sessions -> HTTP 429 (Retry-After={retry_after}s)"
        )

    print(f"\n[HOÀN TẤT] Toàn bộ {len(evidence)} bước kiểm chứng bảo mật đều PASS 100%.")
    return evidence


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="Địa chỉ gốc của backend đang chạy (mặc định: http://127.0.0.1:8000)",
    )
    parser.add_argument(
        "--in-process",
        action="store_true",
        help="Chạy trực tiếp trên Flask test_client + SQLite tạm (không cần bật server ngoài)",
    )
    parser.add_argument(
        "--skip-rate-limit",
        action="store_true",
        help="Bỏ qua kịch bản 6 (dùng khi đang chạy chung IP với bài đo tải hiệu năng)",
    )
    parser.add_argument(
        "--rate-limit-attempts",
        type=int,
        default=30,
        help="Số request tối đa để kích hoạt ngưỡng 429 trên POST /api/v1/client-sessions",
    )
    parser.add_argument(
        "--json-out",
        default="",
        help="Đường dẫn file JSON xuất bằng chứng kiểm thử (đã tự động ẩn token)",
    )
    args = parser.parse_args(argv)

    if args.in_process:
        print("[CHẾ ĐỘ] Chạy demo bảo mật nội bộ (--in-process, SQLite cô lập)...")
        evidence = run_in_process_demo(args.rate_limit_attempts, args.skip_rate_limit)
    else:
        print(f"[CHẾ ĐỘ] Chạy demo bảo mật trực tiếp tới {args.base_url} ...")
        transport = make_http_transport(args.base_url)
        evidence = execute_security_scenarios(
            transport,
            rate_limit_max_attempts=max(args.rate_limit_attempts, 5),
            skip_rate_limit=args.skip_rate_limit,
        )

    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"[BẰNG CHỨNG] Đã lưu nhật ký HTTP đã ẩn token tại: {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
