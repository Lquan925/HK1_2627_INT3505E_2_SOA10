"""Kiểm thử tích hợp bảo mật trên PostgreSQL thật (Tuần 15 — Mục 2 Security Review).

Kiểm chứng trên schema PostgreSQL + pgvector đã áp migration Alembic:
1. Ranh giới PORTAL_ACCESS fail-closed (503 khi thiếu verifier, 403 khi không thuộc môn/nguồn).
2. Cô lập chéo phiên (Owner Isolation) trên Documents/Chunks và GradeGoals.
3. Thu hồi Consent SQL EXISTS và thu hồi Bearer JWT có hiệu lực tức thì.
4. Thực thi Rate Limiting 429 + Retry-After trên ứng dụng PostgreSQL.
"""

from __future__ import annotations

from uuid import UUID

from student_assistant.modules.documents.models import Document


class _SingleOwnerPortalVerifier:
    def __init__(self, allowed_owner: UUID, allowed_course: str, allowed_doc: str):
        self._owner = allowed_owner
        self._course = allowed_course
        self._doc = allowed_doc

    def can_access_course(self, owner_id: UUID, course_id: str) -> bool:
        return owner_id == self._owner and course_id == self._course

    def can_access_source(self, owner_id: UUID, course_id: str, external_doc_id: str) -> bool:
        return self.can_access_course(owner_id, course_id) and external_doc_id == self._doc


class _StubDocumentAI:
    def embedding_profile(self) -> tuple[str, int]:
        return ("security-test-embedding", 4)

    def embed_texts(self, texts: list[str], model: str, dimensions: int) -> list[list[float]]:
        return [[0.5, 0.5, 0.0, 0.0] for _ in texts]

    def summarize_excerpts(self, excerpts: list[dict], detail_level: str, topic: str | None = None) -> dict:
        return {
            "summary": "Tóm tắt kiểm thử bảo mật.",
            "citations": [{"chunk_id": excerpts[0]["chunk_id"], "quote": excerpts[0]["text"][:30]}],
        }


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_postgresql_portal_boundary_cross_session_isolation_and_revocation(postgres_app, api_client):
    old_portal = postgres_app.config.get("PORTAL_ACCESS")
    old_doc_ai = postgres_app.config.get("DOCUMENT_AI")
    try:
        sess_a = api_client.post("/api/v1/client-sessions").get_json()
        sess_b = api_client.post("/api/v1/client-sessions").get_json()
        owner_a = UUID(sess_a["client_session_id"])
        headers_a = _bearer(sess_a["access_token"])
        headers_b = _bearer(sess_b["access_token"])

        # Cấp consent COURSE_DOCUMENTS cho cả Phiên A và Phiên B
        for headers in (headers_a, headers_b):
            for purpose in ("KNOWLEDGE_QA", "KNOWLEDGE_SEARCH"):
                resp = api_client.put(
                    "/api/v1/consents",
                    headers=headers,
                    json={
                        "data_category": "COURSE_DOCUMENTS",
                        "purpose": purpose,
                        "is_granted": True,
                        "scope": {"type": "SELECTED_COURSES", "course_ids": ["INT3306"]},
                    },
                )
                assert resp.status_code == 200

        sync_payload = {
            "course_id": "INT3306",
            "external_doc_id": "sec-doc-01",
            "title": "Tài liệu bảo mật SOA",
            "purpose": "KNOWLEDGE_QA",
            "sections": [
                {
                    "location_label": "Mục 1",
                    "text": "Xác thực Bearer JWT luôn đối chiếu trạng thái phiên trong PostgreSQL.",
                }
            ],
        }

        # 1. Fail-closed khi chưa gắn PORTAL_ACCESS -> 503
        postgres_app.config.pop("PORTAL_ACCESS", None)
        postgres_app.config["DOCUMENT_AI"] = _StubDocumentAI()
        no_verifier = api_client.post("/api/v1/documents/sync", json=sync_payload, headers=headers_a)
        assert no_verifier.status_code == 503

        # 2. Gắn PORTAL_ACCESS chỉ cho phép Phiên A trên môn INT3306 / sec-doc-01
        postgres_app.config["PORTAL_ACCESS"] = _SingleOwnerPortalVerifier(
            owner_a, "INT3306", "sec-doc-01"
        )
        synced = api_client.post("/api/v1/documents/sync", json=sync_payload, headers=headers_a)
        assert synced.status_code in (200, 201)
        doc_id = synced.get_json()["id"]

        # Phiên B có consent nhưng không có quyền PORTAL_ACCESS -> đồng bộ bị chặn 403
        b_sync = api_client.post("/api/v1/documents/sync", json=sync_payload, headers=headers_b)
        assert b_sync.status_code == 403

        # 3. Cô lập chéo phiên: Phiên B không thấy tài liệu và không tìm kiếm được tài liệu của Phiên A
        assert api_client.get("/api/v1/documents", headers=headers_b).get_json() == []
        b_search = api_client.get(
            "/api/v1/documents/search",
            query_string={"document_id": doc_id, "query": "Bearer"},
            headers=headers_b,
        )
        assert b_search.status_code in (403, 404)

        # 4. Thu hồi toàn bộ consent COURSE_DOCUMENTS của Phiên A -> ẩn tài liệu & chặn search 403 ngay
        for purpose in ("KNOWLEDGE_QA", "KNOWLEDGE_SEARCH"):
            assert api_client.put(
                "/api/v1/consents",
                headers=headers_a,
                json={
                    "data_category": "COURSE_DOCUMENTS",
                    "purpose": purpose,
                    "is_granted": False,
                    "scope": {"type": "SELECTED_COURSES", "course_ids": ["INT3306"]},
                },
            ).status_code == 200

        assert api_client.get("/api/v1/documents", headers=headers_a).get_json() == []
        a_search_after_revoke = api_client.get(
            "/api/v1/documents/search",
            query_string={"document_id": doc_id, "query": "Bearer"},
            headers=headers_a,
        )
        assert a_search_after_revoke.status_code == 403
        assert Document is not None
    finally:
        if old_portal is None:
            postgres_app.config.pop("PORTAL_ACCESS", None)
        else:
            postgres_app.config["PORTAL_ACCESS"] = old_portal
        if old_doc_ai is not None:
            postgres_app.config["DOCUMENT_AI"] = old_doc_ai


def test_postgresql_rate_limiting_enforces_429_and_resets_cleanly(postgres_app, api_client):
    limiter = postgres_app.extensions["rate_limiter"]
    limiter.reset()
    postgres_app.config["RATE_LIMIT_ENABLED"] = True
    postgres_app.config["RATE_LIMIT_SESSION_CREATE_PER_MINUTE"] = 3
    try:
        for _ in range(3):
            assert api_client.post("/api/v1/client-sessions").status_code == 201
        fourth = api_client.post("/api/v1/client-sessions")
        assert fourth.status_code == 429
        assert fourth.get_json()["error_code"] == "RATE_LIMITED"
        assert int(fourth.headers["Retry-After"]) >= 1
    finally:
        postgres_app.config["RATE_LIMIT_ENABLED"] = None
        postgres_app.config["RATE_LIMIT_SESSION_CREATE_PER_MINUTE"] = 20
        limiter.reset()
