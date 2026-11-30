"""Pytest fixtures for real-PostgreSQL API integration tests.

Creates an isolated temporary PostgreSQL schema, runs Alembic migrations, loads
deterministic fixtures from scripts/seed_integration.py, and stubs AI provider
adapters so tests execute fast without external API keys.
"""

from __future__ import annotations

from datetime import datetime, timezone
import importlib.util
import os
from pathlib import Path
from uuid import UUID, uuid4

from flask_migrate import upgrade
import pytest
import sqlalchemy as sa

from student_assistant import create_app
from student_assistant.extensions import db
from student_assistant.modules.chat.models import (
    ChatCitation,
    ChatMessage,
    ChatSession,
    MessageDocument,
)
from student_assistant.modules.documents.errors import DocumentError


MIGRATIONS_DIR = str(Path(__file__).resolve().parents[2] / "migrations")


def _load_seed_module():
    candidates = []
    env_path = os.environ.get("SEED_INTEGRATION_PATH")
    if env_path:
        candidates.append(Path(env_path))
    candidates.extend([
        Path(__file__).resolve().parents[3] / "scripts" / "seed_integration.py",
        Path("/app/scripts/seed_integration.py"),
        Path("/tmp/seed_integration.py"),
    ])
    for candidate in candidates:
        if candidate.is_file():
            spec = importlib.util.spec_from_file_location("seed_integration", candidate)
            module = importlib.util.module_from_spec(spec)
            assert spec.loader is not None
            spec.loader.exec_module(module)
            return module
    raise FileNotFoundError(
        "Could not locate scripts/seed_integration.py. "
        "Mount ./scripts:/app/scripts:ro in Docker or set SEED_INTEGRATION_PATH."
    )


class AllowPortalAccess:
    """Test verifier implementing PortalAccess for seeded courses/sources."""

    def can_access_course(self, owner_id: UUID, course_id: str) -> bool:
        return True

    def can_access_source(self, owner_id: UUID, course_id: str, external_doc_id: str) -> bool:
        return True


class MockDocumentAIAdapter:
    """Deterministic local stub replacing external Embedding & LLM calls."""

    MODEL = "mock-embedding-v1"
    DIMENSIONS = 8

    def embedding_profile(self) -> tuple[str, int]:
        return self.MODEL, self.DIMENSIONS

    def embed_texts(self, texts: list[str], model: str, dimensions: int) -> list[list[float]]:
        vectors = []
        for text in texts:
            lower = text.lower()
            if "soa" in lower or "rest" in lower or "dịch vụ" in lower:
                vectors.append([0.85, 0.35, 0.1, 0.1, 0.0, 0.0, 0.0, 0.0])
            elif "bst" in lower or "bfs" in lower or "cây" in lower or "đồ thị" in lower:
                vectors.append([0.1, 0.1, 0.85, 0.35, 0.0, 0.0, 0.0, 0.0])
            else:
                # Orthogonal to seeded chunks so out-of-scope queries trigger INSUFFICIENT_CONTEXT.
                vectors.append([0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0])
        return vectors

    def summarize_excerpts(self, excerpts: list[dict], detail_level: str, topic: str | None) -> dict:
        first = excerpts[0]
        quote = first["text"][:80].strip()
        prefix = f"[{detail_level}]" + (f" Chủ đề '{topic}': " if topic else " ")
        return {
            "summary": f"{prefix}Tóm tắt nội dung từ tài liệu: {quote}",
            "citations": [{"chunk_id": first["chunk_id"], "quote": quote}],
        }


class MockChatAIAdapter:
    """Deterministic local stub implementing ChatAI protocol for GENERAL and COURSE_CONTEXT."""

    def answer_question(self, question: str, excerpts: list[dict], *, history: list[dict], mode: str) -> dict:
        if mode == "GENERAL":
            return {
                "content": f"[GENERAL] Trả lời tham khảo cho câu hỏi: {question}",
                "answer_status": "ANSWERED",
                "has_external_knowledge": True,
                "external_knowledge_note": "Kiến thức chung, không dựa trên tài liệu Portal.",
                "citations": [],
            }
        if not excerpts:
            return {
                "content": "Chưa có đủ tài liệu phù hợp để trả lời câu hỏi.",
                "answer_status": "INSUFFICIENT_CONTEXT",
                "has_external_knowledge": False,
                "external_knowledge_note": None,
                "citations": [],
            }
        first = excerpts[0]
        quote = first["text"][:80].strip()
        return {
            "content": f"Theo tài liệu môn học: {quote}",
            "answer_status": "ANSWERED",
            "has_external_knowledge": False,
            "external_knowledge_note": None,
            "citations": [{"chunk_id": first["chunk_id"], "quote": quote}],
        }


class DBDocumentChatAdapter:
    """Real PostgreSQL-backed summary persistence adapter for Documents API."""

    def validate_summary_session(
        self, owner_id: UUID, session_id: UUID, mode: str, course_id: str | None
    ) -> None:
        session = db.session.scalar(
            sa.select(ChatSession).where(
                ChatSession.id == session_id,
                ChatSession.client_session_id == owner_id,
            )
        )
        if session is None or session.mode != mode or session.course_id != course_id:
            raise DocumentError(404, "CHAT_SESSION_NOT_FOUND", "Phiên hội thoại không hợp lệ.")

    def save_summary(
        self,
        *,
        owner_id: UUID,
        session_id: UUID | None,
        mode: str,
        course_id: str | None,
        summary: str,
        is_partial_content: bool,
        coverage_note: str,
        source_revisions: dict[UUID, str | None],
        citations: list[dict],
    ) -> tuple[UUID, UUID]:
        if session_id is None:
            chat_session = ChatSession(
                client_session_id=owner_id,
                mode=mode,
                course_id=course_id,
            )
            db.session.add(chat_session)
            db.session.flush()
            session_id = chat_session.id

        message = ChatMessage(
            chat_session_id=session_id,
            role="ASSISTANT",
            message_type="SUMMARY",
            content=summary,
            answer_status="ANSWERED",
            has_external_knowledge=False,
            external_knowledge_note=None,
            is_partial_content=is_partial_content,
            coverage_note=coverage_note,
        )
        db.session.add(message)
        db.session.flush()

        for doc_id, revision in source_revisions.items():
            db.session.add(
                MessageDocument(
                    message_id=message.id,
                    document_id=doc_id,
                    source_revision_snapshot=revision,
                    used_purpose="DOCUMENT_SUMMARY",
                )
            )
        db.session.flush()

        for item in citations:
            db.session.add(
                ChatCitation(
                    message_id=message.id,
                    chunk_id=UUID(item["chunk_id"]),
                    quoted_snippet=item["quoted_snippet"],
                    document_title_snapshot=item["document_title"],
                    location_label=item["location_label"],
                )
            )
        db.session.flush()
        return session_id, message.id

    def summary_citation_title(self, owner_id: UUID, document_id: UUID, chunk_id: UUID) -> str | None:
        return db.session.scalar(
            sa.select(ChatCitation.document_title_snapshot)
            .join(ChatMessage, ChatMessage.id == ChatCitation.message_id)
            .join(ChatSession, ChatSession.id == ChatMessage.chat_session_id)
            .where(
                ChatSession.client_session_id == owner_id,
                ChatCitation.chunk_id == chunk_id,
            )
            .limit(1)
        )


def _resolve_test_db_url():
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url and os.environ.get("TEST_DB_HOST"):
        database_url = sa.URL.create(
            "postgresql+psycopg",
            username=os.environ.get("TEST_DB_USER", "ai_student_assistant"),
            password=os.environ.get("TEST_DB_PASSWORD"),
            host=os.environ["TEST_DB_HOST"],
            port=int(os.environ.get("TEST_DB_PORT", "5432")),
            database=os.environ.get("TEST_DB_NAME", "ai_student_assistant"),
        )
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL or TEST_DB_HOST to run PostgreSQL E2E tests")
    url = sa.engine.make_url(database_url)
    if url.get_backend_name() != "postgresql":
        pytest.fail("TEST_DATABASE_URL must point to PostgreSQL with pgvector")
    return url


@pytest.fixture(scope="module")
def e2e_context():
    """Spin up an isolated PostgreSQL schema, migrate, seed, and yield (app, seed_summary)."""
    url = _resolve_test_db_url()
    seed_module = _load_seed_module()
    schema = f"e2e_test_{uuid4().hex}"
    admin = sa.create_engine(url)
    with admin.begin() as connection:
        connection.execute(sa.text(f'CREATE SCHEMA "{schema}"'))

    app = None
    try:
        mock_ai = MockDocumentAIAdapter()
        app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": url,
            "SQLALCHEMY_ENGINE_OPTIONS": {
                "connect_args": {"options": f"-csearch_path={schema},public"},
            },
            "LLM_PROVIDER": "mock",
            "LLM_API_KEY": "mock-key",
            "LLM_MODEL": "mock-llm",
            "EMBEDDING_PROVIDER": "mock",
            "EMBEDDING_API_KEY": "mock-key",
            "EMBEDDING_MODEL": MockDocumentAIAdapter.MODEL,
            "PORTAL_ACCESS": AllowPortalAccess(),
            "DOCUMENT_AI": mock_ai,
            "DOCUMENT_CHAT": DBDocumentChatAdapter(),
            "CHAT_EMBEDDING": mock_ai,
            "CHAT_AI": MockChatAIAdapter(),
        })
        with app.app_context():
            upgrade(directory=MIGRATIONS_DIR)
            seed_summary = seed_module.seed_integration_data()
        yield app, seed_summary
    finally:
        if app is not None:
            with app.app_context():
                db.session.remove()
                db.engine.dispose()
        try:
            with admin.begin() as connection:
                connection.execute(sa.text(f'DROP SCHEMA "{schema}" CASCADE'))
        finally:
            admin.dispose()


@pytest.fixture(autouse=True)
def mock_integrations(monkeypatch):
    """Ensure no test ever calls external LLM/Embedding APIs via integrations/."""
    import student_assistant.integrations.embeddings as embeddings_mod
    import student_assistant.integrations.llm as llm_mod

    def _fake_embed(texts, **_kwargs):
        return MockDocumentAIAdapter().embed_texts(
            list(texts), MockDocumentAIAdapter.MODEL, MockDocumentAIAdapter.DIMENSIONS
        )

    def _fake_chat(messages, **_kwargs):
        return {
            "content": "Phản hồi mô phỏng từ mock LLM.",
            "has_external_knowledge": False,
            "external_knowledge_note": None,
        }

    for attr in ("embed_texts", "create_embeddings", "get_embeddings"):
        if hasattr(embeddings_mod, attr):
            monkeypatch.setattr(embeddings_mod, attr, _fake_embed)
    for attr in ("generate_response", "chat_completion", "complete"):
        if hasattr(llm_mod, attr):
            monkeypatch.setattr(llm_mod, attr, _fake_chat)


@pytest.fixture(scope="module")
def e2e_app(e2e_context):
    app, _ = e2e_context
    return app


@pytest.fixture(scope="module")
def seed_data(e2e_context):
    _, seed_summary = e2e_context
    return seed_summary


@pytest.fixture
def client(e2e_app):
    return e2e_app.test_client()


@pytest.fixture
def auth_headers():
    def _headers(token: str) -> dict[str, str]:
        return {"X-Session-Token": token}

    return _headers
