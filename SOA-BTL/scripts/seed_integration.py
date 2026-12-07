"""Idempotent integration seed script for automated E2E/integration tests.

Creates two anonymous ClientSessions (session_a with full consents for INT3306 &
INT2203, session_b without consents for isolation/403 tests), INDEXED documents with
DocumentAccess and DocumentChunk embeddings for both courses, and one GradeGoal for
session_a in INT3306.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import sys
from uuid import NAMESPACE_URL, UUID, uuid5

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert


def _ensure_backend_on_path() -> None:
    """Allow running directly from repo root, /app/scripts, or copied temp paths."""
    candidates = []
    file_path = globals().get("__file__")
    if file_path:
        candidates.append(Path(file_path).resolve().parents[1] / "backend" / "src")
    candidates.extend([
        Path("/app/backend/src"),
        Path.cwd() / "backend" / "src",
        Path.cwd() / "src",
    ])
    for candidate in candidates:
        if (candidate / "student_assistant").is_dir():
            path_str = str(candidate)
            if path_str not in sys.path:
                sys.path.insert(0, path_str)
            return


_ensure_backend_on_path()

from student_assistant.extensions import db  # noqa: E402
from student_assistant.factory import create_app  # noqa: E402
from student_assistant.modules.auth.models import (  # noqa: E402
    ClientSession,
    ConsentCourse,
    DataConsent,
)
from student_assistant.modules.documents.models import (  # noqa: E402
    Document,
    DocumentAccess,
    DocumentChunk,
)
from student_assistant.modules.grade_planning.models import GradeGoal  # noqa: E402


# Fixed test-only credentials (never use in production).
SESSION_A_TOKEN = "integration-test-token-session-a"
SESSION_B_TOKEN = "integration-test-token-session-b"

COURSES = ("INT3306", "INT2203")

EMBEDDING_MODEL = "mock-embedding-v1"
EMBEDDING_DIMENSION = 8

# Valid (data_category, purpose) pairs per ck_data_consents_category_purpose.
SESSION_A_CONSENTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "COURSE_DOCUMENTS",
        ("KNOWLEDGE_QA", "KNOWLEDGE_SEARCH", "DOCUMENT_SUMMARY", "LEARNING_ANALYSIS"),
    ),
    (
        "GRADE_BOOK",
        ("GRADE_PLANNING", "LEARNING_ANALYSIS", "QUIZ_REVIEW", "COMMENT_SUGGESTION"),
    ),
    (
        "QUIZ_SUBMISSIONS",
        ("QUIZ_REVIEW", "COMMENT_SUGGESTION", "LEARNING_ANALYSIS"),
    ),
)


def seed_id(name: str) -> UUID:
    """Generate a deterministic UUIDv5 for repeatable integration fixtures."""
    return uuid5(NAMESPACE_URL, f"https://student-assistant.example/integration/{name}")


def _hash_token(raw_token: str) -> str:
    return sha256(raw_token.encode("utf-8")).hexdigest()


def _insert_if_missing(model, **values) -> bool:
    table = model.__table__
    statement = (
        insert(table)
        .values(**values)
        .on_conflict_do_nothing()
        .returning(*table.primary_key.columns)
    )
    return db.session.execute(statement).first() is not None


def seed_integration_data() -> dict:
    """Insert deterministic integration fixtures without overwriting existing rows.

    Must be called inside an active Flask application context backed by PostgreSQL
    with migrations applied.
    """
    required_tables = {
        "alembic_version",
        ClientSession.__tablename__,
        DataConsent.__tablename__,
        ConsentCourse.__tablename__,
        Document.__tablename__,
        DocumentAccess.__tablename__,
        DocumentChunk.__tablename__,
        GradeGoal.__tablename__,
    }
    if db.engine.dialect.name != "postgresql":
        raise RuntimeError("Integration seed requires PostgreSQL with pgvector.")
    existing_tables = set(sa.inspect(db.engine).get_table_names())
    missing_tables = required_tables - existing_tables
    if missing_tables:
        raise RuntimeError(
            f"Missing database tables: {sorted(missing_tables)}. Run `db upgrade` first."
        )

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(days=30)

    session_a_id = seed_id("session_a")
    session_b_id = seed_id("session_b")

    doc_int3306_id = seed_id("session_a/document/INT3306")
    doc_int2203_id = seed_id("session_a/document/INT2203")
    gen_int3306_id = seed_id("session_a/document/INT3306/gen-1")
    gen_int2203_id = seed_id("session_a/document/INT2203/gen-1")
    grade_goal_id = seed_id("session_a/grade_goal/INT3306/COURSE_FINAL")

    documents_spec = (
        {
            "id": doc_int3306_id,
            "course_id": "INT3306",
            "external_doc_id": "portal-int3306-lecture-01",
            "title": "INT3306 - Bài giảng 1: Tổng quan Kiến trúc hướng dịch vụ (SOA)",
            "source_url": "https://portal.example.edu.vn/courses/INT3306/docs/lecture-01",
            "source_revision": "rev-2026-01",
            "active_index_generation": gen_int3306_id,
            "chunks": (
                {
                    "id": seed_id("session_a/document/INT3306/chunk-0"),
                    "chunk_index": 0,
                    "location_label": "Slide 1-5",
                    "content": (
                        "Kiến trúc hướng dịch vụ (SOA) tổ chức phần mềm thành các dịch vụ "
                        "độc lập, liên kết lỏng lẻo (loose coupling) và giao tiếp qua hợp đồng chuẩn."
                    ),
                    "embedding": [0.9, 0.2, 0.1, 0.1, 0.0, 0.0, 0.0, 0.0],
                },
                {
                    "id": seed_id("session_a/document/INT3306/chunk-1"),
                    "chunk_index": 1,
                    "location_label": "Slide 6-10",
                    "content": (
                        "REST API sử dụng HTTP methods chuẩn (GET, POST, PUT, PATCH, DELETE) "
                        "và đặc tả OpenAPI 3.0 để thống nhất request/response giữa client và backend."
                    ),
                    "embedding": [0.7, 0.6, 0.1, 0.1, 0.0, 0.0, 0.0, 0.0],
                },
            ),
        },
        {
            "id": doc_int2203_id,
            "course_id": "INT2203",
            "external_doc_id": "portal-int2203-lecture-01",
            "title": "INT2203 - Bài giảng 1: Cấu trúc dữ liệu Cây và Đồ thị",
            "source_url": "https://portal.example.edu.vn/courses/INT2203/docs/lecture-01",
            "source_revision": "rev-2026-01",
            "active_index_generation": gen_int2203_id,
            "chunks": (
                {
                    "id": seed_id("session_a/document/INT2203/chunk-0"),
                    "chunk_index": 0,
                    "location_label": "Trang 1-4",
                    "content": (
                        "Cây tìm kiếm nhị phân (BST) duy trì tính chất khóa nút trái nhỏ hơn "
                        "nút gốc và khóa nút phải lớn hơn nút gốc, hỗ trợ tìm kiếm trung bình O(log n)."
                    ),
                    "embedding": [0.1, 0.1, 0.9, 0.2, 0.0, 0.0, 0.0, 0.0],
                },
                {
                    "id": seed_id("session_a/document/INT2203/chunk-1"),
                    "chunk_index": 1,
                    "location_label": "Trang 5-9",
                    "content": (
                        "Thuật toán duyệt đồ thị theo chiều rộng (BFS) dùng hàng đợi để tìm "
                        "đường đi ngắn nhất trên đồ thị không trọng số."
                    ),
                    "embedding": [0.1, 0.1, 0.7, 0.6, 0.0, 0.0, 0.0, 0.0],
                },
            ),
        },
    )

    inserted = 0
    with db.session.begin():
        # 1. Seed two anonymous client sessions (session_a with consent, session_b without consent).
        inserted += int(
            _insert_if_missing(
                ClientSession,
                id=session_a_id,
                token_hash=_hash_token(SESSION_A_TOKEN),
                created_at=now,
                expires_at=expires_at,
                revoked_at=None,
            )
        )
        inserted += int(
            _insert_if_missing(
                ClientSession,
                id=session_b_id,
                token_hash=_hash_token(SESSION_B_TOKEN),
                created_at=now,
                expires_at=expires_at,
                revoked_at=None,
            )
        )

        # 2. Seed consents & course scopes for session_a; session_b intentionally has none.
        for category, purposes in SESSION_A_CONSENTS:
            for purpose in purposes:
                consent_id = seed_id(f"session_a/consent/{category}/{purpose}")
                inserted += int(
                    _insert_if_missing(
                        DataConsent,
                        id=consent_id,
                        client_session_id=session_a_id,
                        data_category=category,
                        purpose=purpose,
                        is_granted=True,
                        scope_type="SELECTED_COURSES",
                        updated_at=now,
                        granted_at=now,
                        revoked_at=None,
                    )
                )
                for course_id in COURSES:
                    inserted += int(
                        _insert_if_missing(
                            ConsentCourse,
                            consent_id=consent_id,
                            course_id=course_id,
                        )
                    )

        # 3. Seed INDEXED documents, access permissions, and chunks for INT3306 & INT2203.
        for doc in documents_spec:
            inserted += int(
                _insert_if_missing(
                    Document,
                    id=doc["id"],
                    client_session_id=session_a_id,
                    course_id=doc["course_id"],
                    external_doc_id=doc["external_doc_id"],
                    title=doc["title"],
                    source_url=doc["source_url"],
                    source_revision=doc["source_revision"],
                    active_index_generation=doc["active_index_generation"],
                    index_status="INDEXED",
                    is_partial_content=False,
                    created_at=now,
                    updated_at=now,
                )
            )
            inserted += int(
                _insert_if_missing(
                    DocumentAccess,
                    document_id=doc["id"],
                    access_status="ALLOWED",
                    last_checked_at=now,
                    permission_source="PORTAL_VERIFIER",
                )
            )
            for chunk in doc["chunks"]:
                inserted += int(
                    _insert_if_missing(
                        DocumentChunk,
                        id=chunk["id"],
                        document_id=doc["id"],
                        index_generation=doc["active_index_generation"],
                        source_revision=doc["source_revision"],
                        chunk_index=chunk["chunk_index"],
                        content=chunk["content"],
                        location_label=chunk["location_label"],
                        embedding=chunk["embedding"],
                        embedding_model=EMBEDDING_MODEL,
                        created_at=now,
                    )
                )

        # 4. Seed one GradeGoal for session_a in INT3306.
        inserted += int(
            _insert_if_missing(
                GradeGoal,
                id=grade_goal_id,
                client_session_id=session_a_id,
                course_id="INT3306",
                scope_type="COURSE_FINAL",
                quiz_group_id=None,
                target_score=Decimal("8.5"),
                max_scale=Decimal("10.0"),
                grading_rule="WEIGHTED_AVERAGE",
                data_source="MANUAL",
                updated_at=now,
            )
        )

    return {
        "inserted_records": inserted,
        "courses": list(COURSES),
        "embedding_model": EMBEDDING_MODEL,
        "embedding_dimension": EMBEDDING_DIMENSION,
        "session_a": {
            "id": str(session_a_id),
            "token": SESSION_A_TOKEN,
            "consented_courses": list(COURSES),
        },
        "session_b": {
            "id": str(session_b_id),
            "token": SESSION_B_TOKEN,
            "consented_courses": [],
        },
        "documents": {
            "INT3306": {
                "document_id": str(doc_int3306_id),
                "chunk_ids": [
                    str(seed_id("session_a/document/INT3306/chunk-0")),
                    str(seed_id("session_a/document/INT3306/chunk-1")),
                ],
            },
            "INT2203": {
                "document_id": str(doc_int2203_id),
                "chunk_ids": [
                    str(seed_id("session_a/document/INT2203/chunk-0")),
                    str(seed_id("session_a/document/INT2203/chunk-1")),
                ],
            },
        },
        "grade_goal_id": str(grade_goal_id),
    }


def main() -> int:
    app = create_app()
    with app.app_context():
        summary = seed_integration_data()

    print(
        f"[seed_integration] Complete: {summary['inserted_records']} new records inserted "
        "(existing records preserved)."
    )
    print(
        f"  session_a: id={summary['session_a']['id']} | "
        f"X-Session-Token={summary['session_a']['token']} | "
        f"consents=COURSE_DOCUMENTS,GRADE_BOOK,QUIZ_SUBMISSIONS ({', '.join(COURSES)})"
    )
    print(
        f"  session_b: id={summary['session_b']['id']} | "
        f"X-Session-Token={summary['session_b']['token']} | consents=NONE"
    )
    for course_id, doc_info in summary["documents"].items():
        print(
            f"  document[{course_id}]: id={doc_info['document_id']} | "
            f"chunks={doc_info['chunk_ids']}"
        )
    print(f"  grade_goal[INT3306]: id={summary['grade_goal_id']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
