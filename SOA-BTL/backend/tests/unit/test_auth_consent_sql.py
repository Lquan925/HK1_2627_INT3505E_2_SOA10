"""Consent checks use current SQL state and correlate each document's course."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
import sqlalchemy as sa

from student_assistant import create_app
from student_assistant.extensions import db
from student_assistant.modules.auth.models import ClientSession, ConsentCourse, DataConsent
from student_assistant.modules.documents.models import Document
from student_assistant.shared.auth import consent_clause, has_consent


NOW = datetime.now(timezone.utc)


@pytest.fixture
def owners(tmp_path):
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI":
                      "sqlite:///" + (tmp_path / "consent.sqlite").as_posix()})
    with app.app_context():
        @sa.event.listens_for(db.engine, "connect")
        def configure_sqlite(connection, _record):
            connection.create_function("btrim", 1, lambda value: value.strip())
            connection.execute("PRAGMA foreign_keys=ON")

        tables = [model.__table__ for model in (ClientSession, DataConsent, ConsentCourse, Document)]
        db.metadata.create_all(db.engine, tables=tables)
        ids = (uuid4(), uuid4())
        for owner in ids:
            db.session.add(ClientSession(id=owner, token_hash=owner.hex,
                                         created_at=NOW, expires_at=NOW + timedelta(days=1)))
        db.session.flush()
        for owner in ids:
            for course in ("SOA", "DB"):
                db.session.add(Document(client_session_id=owner, course_id=course,
                                         external_doc_id=course, title=course))
        db.session.commit()
        try:
            yield ids
        finally:
            db.session.remove()
            db.engine.dispose()


def grant(owner, *, category="COURSE_DOCUMENTS", purpose="KNOWLEDGE_QA", courses=("SOA",),
          is_granted=True, granted_at=NOW, revoked_at=None):
    consent = DataConsent(client_session_id=owner, data_category=category, purpose=purpose,
                          scope_type="SELECTED_COURSES" if courses else "ALL_AUTHORIZED_COURSES",
                          is_granted=is_granted, granted_at=granted_at, revoked_at=revoked_at)
    db.session.add(consent)
    db.session.flush()
    for course in courses:
        db.session.add(ConsentCourse(consent_id=consent.id, course_id=course))
    db.session.commit()
    return consent


def visible_courses(owner, category="COURSE_DOCUMENTS", purpose="KNOWLEDGE_QA"):
    return db.session.scalars(sa.select(Document.course_id).where(
        Document.client_session_id == owner,
        consent_clause(owner, category, purpose, Document.course_id),
    ).order_by(Document.course_id)).all()


def test_selected_course_is_correlated_to_each_outer_document(owners):
    owner, _ = owners
    grant(owner)
    assert visible_courses(owner) == ["SOA"]
    assert visible_courses(owner, purpose=None) == ["SOA"]
    assert has_consent(owner, "COURSE_DOCUMENTS", "KNOWLEDGE_QA", "SOA") is True
    assert has_consent(owner, "COURSE_DOCUMENTS", "KNOWLEDGE_QA", "DB") is False
    assert has_consent(owner, "COURSE_DOCUMENTS", "KNOWLEDGE_QA") is True


def test_consent_does_not_cross_owner_category_or_purpose(owners):
    owner, other = owners
    grant(owner, purpose="LEARNING_ANALYSIS", courses=())
    assert visible_courses(owner, purpose="LEARNING_ANALYSIS") == ["DB", "SOA"]
    assert visible_courses(other, purpose="LEARNING_ANALYSIS") == []
    assert visible_courses(owner, category="QUIZ_SUBMISSIONS", purpose="LEARNING_ANALYSIS") == []
    assert visible_courses(owner, purpose="KNOWLEDGE_QA") == []
    for target, category, purpose in (
        (other, "COURSE_DOCUMENTS", "LEARNING_ANALYSIS"),
        (owner, "QUIZ_SUBMISSIONS", "LEARNING_ANALYSIS"),
        (owner, "COURSE_DOCUMENTS", "KNOWLEDGE_QA"),
    ):
        assert has_consent(target, category, purpose, "SOA") is False


@pytest.mark.parametrize("is_granted,granted_at,revoked_at,expected", [
    (False, None, None, False),
    (True, NOW, None, True),
    (False, NOW, NOW + timedelta(seconds=1), False),
])
def test_only_current_grants_match_sql_and_has_consent(owners, is_granted, granted_at, revoked_at, expected):
    owner, _ = owners
    grant(owner, is_granted=is_granted, granted_at=granted_at, revoked_at=revoked_at)
    assert (visible_courses(owner) == ["SOA"]) is expected
    assert has_consent(owner, "COURSE_DOCUMENTS", "KNOWLEDGE_QA", "SOA") is expected
    assert has_consent(owner, "COURSE_DOCUMENTS", "KNOWLEDGE_QA", "DB") is False


def test_external_scope_narrowing_applies_even_with_stale_orm_identity(owners):
    owner, _ = owners
    consent = grant(owner, courses=())
    consent_id = consent.id
    assert consent.scope_type == "ALL_AUTHORIZED_COURSES"
    assert visible_courses(owner) == ["DB", "SOA"]
    with db.engine.begin() as connection:
        connection.execute(sa.update(DataConsent).where(DataConsent.id == consent_id).values(
            scope_type="SELECTED_COURSES"))
        connection.execute(sa.insert(ConsentCourse).values(consent_id=consent_id, course_id="SOA"))
    assert consent.scope_type == "ALL_AUTHORIZED_COURSES"  # Deliberately stale identity-map value.
    assert visible_courses(owner) == ["SOA"]
    assert has_consent(owner, "COURSE_DOCUMENTS", "KNOWLEDGE_QA", "SOA") is True
    assert has_consent(owner, "COURSE_DOCUMENTS", "KNOWLEDGE_QA", "DB") is False
