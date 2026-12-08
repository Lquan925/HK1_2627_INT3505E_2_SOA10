"""Fixture dùng chung cho kiểm thử cần PostgreSQL.

Mỗi lượt chạy tạo một schema riêng, áp migration rồi xoá đúng schema đó; dữ
liệu ứng dụng và volume PostgreSQL không bị ảnh hưởng.
"""

import os
from pathlib import Path
from uuid import uuid4

from flask_migrate import upgrade
import pytest
import sqlalchemy as sa

from student_assistant import create_app
from student_assistant.extensions import db

MIGRATIONS = str(Path(__file__).resolve().parents[1] / "migrations")

# Secret cố định cho test JWT; 32 byte trở lên để bật nhánh Bearer.
JWT_SECRET = "test-jwt-secret-key-0123456789abcdef"


def _test_database_url() -> str | sa.URL | None:
    """Đọc cấu hình PostgreSQL cho kiểm thử, hỗ trợ cả URL và các biến rời."""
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
    return database_url


@pytest.fixture(scope="module")
def postgres_app():
    """App Flask trỏ vào schema PostgreSQL ngẫu nhiên đã áp migration."""
    database_url = _test_database_url()
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL tests")
    url = sa.engine.make_url(database_url)
    if url.get_backend_name() != "postgresql":
        pytest.fail("TEST_DATABASE_URL must point to PostgreSQL with pgvector")

    schema = "api_test_" + uuid4().hex
    admin = sa.create_engine(url)
    with admin.begin() as connection:
        connection.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
    app = None
    try:
        app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": url,
                "JWT_SECRET": JWT_SECRET,
                "SQLALCHEMY_ENGINE_OPTIONS": {
                    "connect_args": {"options": f"-csearch_path={schema},public"},
                },
            }
        )
        with app.app_context():
            upgrade(directory=MIGRATIONS)
        yield app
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


@pytest.fixture
def clear_database():
    """Dọn schema test theo cả khóa ngoại và ràng buộc trigger PostgreSQL."""
    def clear():
        # Discard any failed transaction left by a negative test.
        db.session.remove()
        try:
            # This dependency lives in a trigger, so sorted_tables cannot see it.
            citations = db.metadata.tables["chat_citations"]
            db.session.execute(citations.delete())
            for table in reversed(db.metadata.sorted_tables):
                if table is not citations:
                    db.session.execute(table.delete())
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

    return clear


@pytest.fixture
def api_client(postgres_app, clear_database):
    """Test client của app PostgreSQL; dữ liệu được dọn sau mỗi test."""
    with postgres_app.app_context():
        try:
            yield postgres_app.test_client()
        finally:
            clear_database()

