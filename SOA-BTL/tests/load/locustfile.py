"""Kịch bản Load Test chuẩn bằng Locust cho AI Student Assistant API.

Mô phỏng hành vi sinh viên thật trên server Waitress + PostgreSQL/pgvector thật:
1. Khởi tạo phiên (POST /api/v1/client-sessions -> Bearer JWT)
2. Cấp consent theo mục đích & môn học (PUT /api/v1/consents)
3. Đồng bộ tài liệu (POST /api/v1/documents/sync -> vector 1536 chiều trên pgvector)
4. Thiết lập mục tiêu điểm & phiên chat (POST /api/v1/grade-goals, POST /api/v1/chat/sessions)
5. Vòng lặp tải hỗn hợp có trọng số:
   - GET  /api/v2/documents               (pagination envelope V2, Bearer-only)
   - GET  /api/v1/documents               (endpoint V1 deprecated, kiểm tra header RFC 8594)
   - GET  /api/v1/documents/search        (tìm kiếm cosine pgvector + Stub Embedding)
   - POST /api/v1/grade-goals/{id}/calculate (tính toán điểm Decimal)
   - POST /api/v1/chat/sessions/{id}/messages (RAG COURSE_CONTEXT & GENERAL + Stub LLM)
   - GET  /api/v2/chat/sessions/{id}/messages (đọc lịch sử chat V2)
   - GET  /api/v1/consents                (đọc danh sách consent)

Biến môi trường cấu hình:
- ``LOAD_PROFILE``: ``full`` (mặc định: toàn bộ luồng gồm RAG/search + DB) hoặc
                    ``db_only`` (tách riêng kịch bản API thuần DB không gọi AI).
- ``LOAD_SHAPE``:   để trống để chạy theo cờ CLI ``-u / -r / -t`` (10 VU, 50 VU, 100 VU),
                    hoặc đặt ``spike`` để chạy Spike Test 10 -> 100 -> 10 VU tự động.
- ``LOAD_WAIT_MIN`` / ``LOAD_WAIT_MAX``: thời gian think-time giữa các thao tác (mặc định 0.5–1.5s).
- ``LOCUST_JSON_SUMMARY``: đường dẫn file JSON xuất tổng hợp số liệu thô sau khi kết thúc.
- ``LOAD_SCENARIO_NAME``: nhãn kịch bản ghi vào file JSON tổng hợp (vd: ``normal_10vu``).
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import random
import time

from locust import HttpUser, LoadTestShape, between, events, task

COURSE_ID = os.getenv("LOAD_COURSE_ID", "7040")
EXTERNAL_DOC_ID = os.getenv("LOAD_EXTERNAL_DOC_ID", "9001")
LOAD_PROFILE = (os.getenv("LOAD_PROFILE") or "full").strip().lower()
LOAD_SHAPE = (os.getenv("LOAD_SHAPE") or "").strip().lower()
WAIT_MIN = float(os.getenv("LOAD_WAIT_MIN") or "0.5")
WAIT_MAX = float(os.getenv("LOAD_WAIT_MAX") or "1.5")
CLEANUP_SESSIONS = (os.getenv("LOAD_CLEANUP_SESSIONS") or "false").strip().lower() == "true"
MAX_TURNS_PER_CHAT = 12

SEARCH_QUERIES = (
    "kiến trúc hướng dịch vụ SOA",
    "versioning v1 v2 deprecation",
    "Bearer JWT xác thực phiên",
    "pgvector cosine tìm kiếm ngữ nghĩa",
    "consent quyền truy xuất dữ liệu",
)

RAG_QUESTIONS = (
    "Theo tài liệu môn học, SOA tổ chức hệ thống theo nguyên tắc nào?",
    "Tài liệu quy định lộ trình nâng cấp API v1 sang v2 ra sao?",
    "Cơ chế kiểm soát quyền consent và cô lập phiên hoạt động như thế nào?",
    "Hệ thống dùng cơ chế gì để tìm kiếm đoạn tài liệu liên quan?",
)

GENERAL_QUESTIONS = (
    "Giải thích ngắn gọn sự khác nhau giữa REST và RPC.",
    "HTTP status 429 và header Retry-After dùng khi nào?",
    "Tại sao cần dùng Decimal thay vì float khi tính điểm trung bình trọng số?",
)

SAMPLE_DOCUMENT_SECTIONS = [
    {
        "location_label": "Chương 1 - Tổng quan SOA",
        "text": (
            "Kiến trúc hướng dịch vụ (SOA) tổ chức hệ thống thành các dịch vụ độc lập, "
            "liên kết lỏng lẻo (loose coupling) và giao tiếp thông qua hợp đồng chuẩn OpenAPI."
        ),
    },
    {
        "location_label": "Chương 2 - Vòng đời API & Versioning",
        "text": (
            "Chiến lược quản lý phiên bản kết hợp URI Path (/api/v1 sang /api/v2) với "
            "header Deprecation và Sunset theo chuẩn RFC 8594 để đảm bảo tương thích ngược."
        ),
    },
    {
        "location_label": "Chương 3 - Xác thực & Consent",
        "text": (
            "Hệ thống dùng Bearer JWT HS256 ngắn hạn 15 phút kết hợp đối chiếu phiên sống "
            "trong PostgreSQL và kiểm tra consent SQL EXISTS cho từng cặp category và purpose."
        ),
    },
    {
        "location_label": "Chương 4 - Tìm kiếm ngữ nghĩa pgvector",
        "text": (
            "Tài liệu được chia đoạn theo ranh giới câu tối đa 1000 ký tự, lập chỉ mục "
            "vector 1536 chiều trong PostgreSQL pgvector và xếp hạng theo khoảng cách cosine."
        ),
    },
]

GRADE_GOAL_PAYLOAD = {
    "course_id": COURSE_ID,
    "scope_type": "COURSE_FINAL",
    "target_score": 8.5,
    "max_scale": 10.0,
    "grading_rule": "WEIGHTED_AVERAGE",
    "data_source": "MANUAL",
}

GRADE_CALC_PAYLOAD = {
    "components": [
        {
            "name": "Giữa kỳ",
            "weight_percent": 40,
            "max_score": 10.0,
            "earned_score": 8.5,
            "is_completed": True,
            "data_source": "MANUAL",
        },
        {
            "name": "Cuối kỳ",
            "weight_percent": 60,
            "max_score": 10.0,
            "earned_score": None,
            "is_completed": False,
            "data_source": "MANUAL",
        },
    ]
}

_RUN_META: dict[str, object] = {"started_at": None, "started_monotonic": None}


@events.test_start.add_listener
def _on_test_start(environment, **_kwargs):
    _RUN_META["started_at"] = datetime.now(timezone.utc).isoformat()
    _RUN_META["started_monotonic"] = time.monotonic()


@events.quitting.add_listener
def _export_json_summary(environment, **_kwargs):
    out_path = (os.getenv("LOCUST_JSON_SUMMARY") or "").strip()
    if not out_path:
        return

    ended_at = datetime.now(timezone.utc).isoformat()
    started_mono = _RUN_META.get("started_monotonic")
    duration = round(time.monotonic() - started_mono, 2) if isinstance(started_mono, float) else 0.0

    stats = environment.stats
    total = stats.total
    error_rate = round((total.num_failures / total.num_requests) * 100.0, 4) if total.num_requests else 0.0

    endpoints = []
    for entry in sorted(stats.entries.values(), key=lambda e: (e.method or "", e.name)):
        ep_err = round((entry.num_failures / entry.num_requests) * 100.0, 4) if entry.num_requests else 0.0
        endpoints.append(
            {
                "method": entry.method,
                "name": entry.name,
                "requests": entry.num_requests,
                "failures": entry.num_failures,
                "error_rate_percent": ep_err,
                "rps": round(entry.total_rps, 3),
                "avg_ms": round(entry.avg_response_time, 2),
                "min_ms": round(entry.min_response_time or 0.0, 2),
                "p50_ms": round(entry.get_response_time_percentile(0.50), 2),
                "p90_ms": round(entry.get_response_time_percentile(0.90), 2),
                "p95_ms": round(entry.get_response_time_percentile(0.95), 2),
                "p99_ms": round(entry.get_response_time_percentile(0.99), 2),
                "max_ms": round(entry.max_response_time, 2),
            }
        )

    failures = [
        {
            "method": err.method,
            "name": err.name,
            "error": str(err.error),
            "occurrences": err.occurrences,
        }
        for err in stats.errors.values()
    ]

    summary = {
        "scenario": os.getenv("LOAD_SCENARIO_NAME") or f"{LOAD_PROFILE}_{LOAD_SHAPE or 'steady'}",
        "profile": LOAD_PROFILE,
        "shape": LOAD_SHAPE or "steady",
        "host": environment.host,
        "started_at": _RUN_META.get("started_at"),
        "ended_at": ended_at,
        "duration_seconds": duration,
        "target_users": getattr(environment.parsed_options, "num_users", None),
        "spawn_rate": getattr(environment.parsed_options, "spawn_rate", None),
        "aggregate": {
            "requests": total.num_requests,
            "failures": total.num_failures,
            "error_rate_percent": error_rate,
            "rps": round(total.total_rps, 3),
            "avg_ms": round(total.avg_response_time, 2),
            "min_ms": round(total.min_response_time or 0.0, 2),
            "p50_ms": round(total.get_response_time_percentile(0.50), 2),
            "p90_ms": round(total.get_response_time_percentile(0.90), 2),
            "p95_ms": round(total.get_response_time_percentile(0.95), 2),
            "p99_ms": round(total.get_response_time_percentile(0.99), 2),
            "max_ms": round(total.max_response_time, 2),
        },
        "endpoints": endpoints,
        "failure_details": failures,
    }

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class _BaseStudentUser(HttpUser):
    abstract = True
    wait_time = between(WAIT_MIN, WAIT_MAX)

    def _headers(self) -> dict[str, str]:
        if self.access_token:
            return {"Authorization": f"Bearer {self.access_token}"}
        return {"X-Session-Token": self.session_token}

    def _refresh_jwt_if_needed(self) -> None:
        if not self.session_token:
            return
        with self.client.post(
            "/api/v1/client-sessions/current/token",
            headers={"X-Session-Token": self.session_token},
            name="POST /api/v1/client-sessions/current/token",
            catch_response=True,
        ) as resp:
            if resp.status_code == 200:
                data = resp.json()
                self.access_token = data.get("access_token")
                resp.success()
            else:
                resp.failure(f"refresh failed: HTTP {resp.status_code}")

    def _bootstrap_session_and_consents(self, consent_pairs: tuple[tuple[str, str], ...]) -> bool:
        self.session_token = ""
        self.access_token = None
        self.goal_id = None
        self.ready = False

        with self.client.post(
            "/api/v1/client-sessions",
            name="POST /api/v1/client-sessions [setup]",
            catch_response=True,
        ) as resp:
            if resp.status_code != 201:
                resp.failure(f"create session failed: HTTP {resp.status_code}")
                return False
            body = resp.json()
            self.session_token = body["session_token"]
            self.access_token = body.get("access_token")
            resp.success()

        for data_category, purpose in consent_pairs:
            payload = {
                "data_category": data_category,
                "purpose": purpose,
                "is_granted": True,
                "scope": {"type": "SELECTED_COURSES", "course_ids": [COURSE_ID]},
            }
            with self.client.put(
                "/api/v1/consents",
                json=payload,
                headers=self._headers(),
                name="PUT /api/v1/consents [setup]",
                catch_response=True,
            ) as resp:
                if resp.status_code != 200:
                    resp.failure(f"grant consent failed: HTTP {resp.status_code}")
                    return False
                resp.success()

        with self.client.post(
            "/api/v1/grade-goals",
            json=GRADE_GOAL_PAYLOAD,
            headers=self._headers(),
            name="POST /api/v1/grade-goals [setup]",
            catch_response=True,
        ) as resp:
            if resp.status_code != 201:
                resp.failure(f"create grade goal failed: HTTP {resp.status_code}")
                return False
            self.goal_id = resp.json()["id"]
            resp.success()

        return True

    def on_stop(self):
        if CLEANUP_SESSIONS and getattr(self, "session_token", ""):
            self.client.delete(
                "/api/v1/client-sessions/current",
                headers=self._headers(),
                name="DELETE /api/v1/client-sessions/current [teardown]",
            )


class StudentFullUser(_BaseStudentUser):
    """Kịch bản đầy đủ mô phỏng sinh viên thật: Auth -> Consent -> Sync/Search -> Grade -> Chat RAG."""

    abstract = LOAD_PROFILE == "db_only"

    def _create_chat_session(self, mode: str) -> str | None:
        payload = (
            {"mode": "COURSE_CONTEXT", "course_id": COURSE_ID, "course_name": "SOA"}
            if mode == "COURSE_CONTEXT"
            else {"mode": "GENERAL"}
        )
        with self.client.post(
            "/api/v1/chat/sessions",
            json=payload,
            headers=self._headers(),
            name=f"POST /api/v1/chat/sessions [{mode}]",
            catch_response=True,
        ) as resp:
            if resp.status_code != 201:
                resp.failure(f"create chat session failed: HTTP {resp.status_code}")
                return None
            resp.success()
            return resp.json()["id"]

    def on_start(self):
        self.doc_id = None
        self.rag_chat_id = None
        self.general_chat_id = None
        self.rag_turns = 0
        self.general_turns = 0

        ok = self._bootstrap_session_and_consents(
            (
                ("COURSE_DOCUMENTS", "KNOWLEDGE_QA"),
                ("COURSE_DOCUMENTS", "KNOWLEDGE_SEARCH"),
                ("COURSE_DOCUMENTS", "DOCUMENT_SUMMARY"),
                ("GRADE_BOOK", "GRADE_PLANNING"),
            )
        )
        if not ok:
            return

        sync_payload = {
            "course_id": COURSE_ID,
            "external_doc_id": EXTERNAL_DOC_ID,
            "title": "SOA-7040 - Tài liệu tổng hợp kiểm thử tải",
            "purpose": "KNOWLEDGE_QA",
            "sections": SAMPLE_DOCUMENT_SECTIONS,
        }
        with self.client.post(
            "/api/v1/documents/sync",
            json=sync_payload,
            headers=self._headers(),
            name="POST /api/v1/documents/sync [setup]",
            catch_response=True,
        ) as resp:
            if resp.status_code not in (200, 201):
                resp.failure(f"sync document failed: HTTP {resp.status_code} {resp.text[:160]}")
                return
            body = resp.json()
            if body.get("index_status") != "INDEXED":
                resp.failure(f"unexpected index_status: {body.get('index_status')}")
                return
            self.doc_id = body["id"]
            resp.success()

        self.rag_chat_id = self._create_chat_session("COURSE_CONTEXT")
        self.general_chat_id = self._create_chat_session("GENERAL")
        self.ready = bool(self.doc_id and self.goal_id and self.rag_chat_id and self.general_chat_id)

    @task(4)
    def list_documents_v2(self):
        if not self.ready:
            return
        with self.client.get(
            f"/api/v2/documents?course_id={COURSE_ID}&limit=20&offset=0",
            headers=self._headers(),
            name="GET /api/v2/documents",
            catch_response=True,
        ) as resp:
            if resp.status_code == 401:
                self._refresh_jwt_if_needed()
                resp.failure("HTTP 401 (triggered JWT refresh)")
            elif resp.status_code != 200:
                resp.failure(f"HTTP {resp.status_code}")
            else:
                body = resp.json()
                if "items" not in body or "pagination" not in body:
                    resp.failure("invalid v2 pagination envelope")
                else:
                    resp.success()

    @task(2)
    def list_documents_v1_deprecated(self):
        if not self.ready:
            return
        with self.client.get(
            f"/api/v1/documents?course_id={COURSE_ID}&limit=20&offset=0",
            headers=self._headers(),
            name="GET /api/v1/documents [deprecated]",
            catch_response=True,
        ) as resp:
            if resp.status_code != 200:
                resp.failure(f"HTTP {resp.status_code}")
            elif resp.headers.get("Deprecation") != "true":
                resp.failure("missing RFC 8594 Deprecation header")
            else:
                resp.success()

    @task(4)
    def search_documents(self):
        if not self.ready:
            return
        query = random.choice(SEARCH_QUERIES)
        with self.client.get(
            "/api/v1/documents/search",
            params={
                "query": query,
                "document_id": self.doc_id,
                "course_id": COURSE_ID,
                "limit": 3,
            },
            headers=self._headers(),
            name="GET /api/v1/documents/search",
            catch_response=True,
        ) as resp:
            if resp.status_code != 200:
                resp.failure(f"HTTP {resp.status_code}: {resp.text[:140]}")
            else:
                hits = resp.json()
                if not isinstance(hits, list) or len(hits) == 0:
                    resp.failure("expected >= 1 search result")
                else:
                    resp.success()

    @task(4)
    def calculate_grade_goal(self):
        if not self.ready:
            return
        with self.client.post(
            f"/api/v1/grade-goals/{self.goal_id}/calculate",
            json=GRADE_CALC_PAYLOAD,
            headers=self._headers(),
            name="POST /api/v1/grade-goals/{id}/calculate",
            catch_response=True,
        ) as resp:
            if resp.status_code != 200:
                resp.failure(f"HTTP {resp.status_code}")
            else:
                body = resp.json()
                if body.get("is_feasible") is not True or body.get("required_avg_remaining_score") != 8.5:
                    resp.failure(f"unexpected grade calc: {body}")
                else:
                    resp.success()

    @task(3)
    def list_consents(self):
        if not self.ready:
            return
        with self.client.get(
            "/api/v1/consents",
            headers=self._headers(),
            name="GET /api/v1/consents",
            catch_response=True,
        ) as resp:
            if resp.status_code != 200:
                resp.failure(f"HTTP {resp.status_code}")
            else:
                resp.success()

    @task(3)
    def send_chat_rag_message(self):
        if not self.ready:
            return
        if self.rag_turns >= MAX_TURNS_PER_CHAT:
            new_id = self._create_chat_session("COURSE_CONTEXT")
            if new_id:
                self.rag_chat_id = new_id
                self.rag_turns = 0

        question = random.choice(RAG_QUESTIONS)
        with self.client.post(
            f"/api/v1/chat/sessions/{self.rag_chat_id}/messages",
            json={"content": question, "document_ids": [self.doc_id]},
            headers=self._headers(),
            name="POST /api/v1/chat/sessions/{id}/messages [RAG]",
            catch_response=True,
        ) as resp:
            if resp.status_code != 200:
                resp.failure(f"HTTP {resp.status_code}: {resp.text[:160]}")
            else:
                body = resp.json()
                if body.get("answer_status") != "ANSWERED" or not body.get("citations"):
                    resp.failure(f"invalid RAG answer: {body.get('answer_status')}")
                else:
                    self.rag_turns += 1
                    resp.success()

    @task(1)
    def list_chat_messages_v2(self):
        if not self.ready or not self.rag_chat_id:
            return
        with self.client.get(
            f"/api/v2/chat/sessions/{self.rag_chat_id}/messages?limit=20&offset=0",
            headers=self._headers(),
            name="GET /api/v2/chat/sessions/{id}/messages",
            catch_response=True,
        ) as resp:
            if resp.status_code != 200:
                resp.failure(f"HTTP {resp.status_code}")
            else:
                body = resp.json()
                if "items" not in body or "pagination" not in body:
                    resp.failure("invalid v2 chat messages envelope")
                else:
                    resp.success()

    @task(1)
    def send_chat_general_message(self):
        if not self.ready:
            return
        if self.general_turns >= MAX_TURNS_PER_CHAT:
            new_id = self._create_chat_session("GENERAL")
            if new_id:
                self.general_chat_id = new_id
                self.general_turns = 0

        question = random.choice(GENERAL_QUESTIONS)
        with self.client.post(
            f"/api/v1/chat/sessions/{self.general_chat_id}/messages",
            json={"content": question},
            headers=self._headers(),
            name="POST /api/v1/chat/sessions/{id}/messages [GENERAL]",
            catch_response=True,
        ) as resp:
            if resp.status_code != 200:
                resp.failure(f"HTTP {resp.status_code}: {resp.text[:160]}")
            else:
                body = resp.json()
                if body.get("answer_status") != "ANSWERED" or body.get("has_external_knowledge") is not True:
                    resp.failure(f"invalid GENERAL answer: {body.get('answer_status')}")
                else:
                    self.general_turns += 1
                    resp.success()


class DbOnlyStudentUser(_BaseStudentUser):
    """Kịch bản tách riêng API thuần DB (không gọi AI): Consents, Documents list V1/V2, Grade Calculate, Chat Sessions."""

    abstract = LOAD_PROFILE != "db_only"

    def on_start(self):
        self.ready = self._bootstrap_session_and_consents(
            (
                ("COURSE_DOCUMENTS", "KNOWLEDGE_SEARCH"),
                ("GRADE_BOOK", "GRADE_PLANNING"),
            )
        )

    @task(4)
    def list_documents_v2(self):
        if not self.ready:
            return
        with self.client.get(
            f"/api/v2/documents?course_id={COURSE_ID}&limit=20&offset=0",
            headers=self._headers(),
            name="GET /api/v2/documents",
            catch_response=True,
        ) as resp:
            if resp.status_code == 200 and "items" in resp.json():
                resp.success()
            else:
                resp.failure(f"HTTP {resp.status_code}")

    @task(2)
    def list_documents_v1_deprecated(self):
        if not self.ready:
            return
        with self.client.get(
            f"/api/v1/documents?course_id={COURSE_ID}&limit=20&offset=0",
            headers=self._headers(),
            name="GET /api/v1/documents [deprecated]",
            catch_response=True,
        ) as resp:
            if resp.status_code == 200:
                resp.success()
            else:
                resp.failure(f"HTTP {resp.status_code}")

    @task(4)
    def calculate_grade(self):
        if not self.ready:
            return
        with self.client.post(
            f"/api/v1/grade-goals/{self.goal_id}/calculate",
            json=GRADE_CALC_PAYLOAD,
            headers=self._headers(),
            name="POST /api/v1/grade-goals/{id}/calculate",
            catch_response=True,
        ) as resp:
            if resp.status_code == 200 and resp.json().get("is_feasible") is True:
                resp.success()
            else:
                resp.failure(f"HTTP {resp.status_code}")

    @task(3)
    def get_consents(self):
        if not self.ready:
            return
        with self.client.get(
            "/api/v1/consents",
            headers=self._headers(),
            name="GET /api/v1/consents",
            catch_response=True,
        ) as resp:
            if resp.status_code == 200:
                resp.success()
            else:
                resp.failure(f"HTTP {resp.status_code}")

    @task(2)
    def update_consent(self):
        if not self.ready:
            return
        payload = {
            "data_category": "COURSE_DOCUMENTS",
            "purpose": "KNOWLEDGE_SEARCH",
            "is_granted": True,
            "scope": {"type": "SELECTED_COURSES", "course_ids": [COURSE_ID]},
        }
        with self.client.put(
            "/api/v1/consents",
            json=payload,
            headers=self._headers(),
            name="PUT /api/v1/consents",
            catch_response=True,
        ) as resp:
            if resp.status_code == 200:
                resp.success()
            else:
                resp.failure(f"HTTP {resp.status_code}")

    @task(2)
    def list_chat_sessions_v2(self):
        if not self.ready:
            return
        with self.client.get(
            "/api/v2/chat/sessions?limit=20&offset=0",
            headers=self._headers(),
            name="GET /api/v2/chat/sessions",
            catch_response=True,
        ) as resp:
            if resp.status_code == 200 and "items" in resp.json():
                resp.success()
            else:
                resp.failure(f"HTTP {resp.status_code}")


if LOAD_SHAPE == "spike":

    class SpikeLoadShape(LoadTestShape):
        """Spike Test: khởi động 10 VU (15s) -> tăng vọt 100 VU (45s) -> hạ tải 10 VU (20s)."""

        stages = (
            {"duration": 15, "users": 10, "spawn_rate": 5},
            {"duration": 60, "users": 100, "spawn_rate": 25},
            {"duration": 80, "users": 10, "spawn_rate": 25},
        )

        def tick(self):
            run_time = self.get_run_time()
            for stage in self.stages:
                if run_time < stage["duration"]:
                    return stage["users"], stage["spawn_rate"]
            return None
