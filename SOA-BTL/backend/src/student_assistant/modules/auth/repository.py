"""Truy cập phiên Extension và trạng thái cấp quyền dữ liệu (UC02).

Mọi truy vấn đều lọc theo ``client_session_id`` của owner hiện tại.
"""

from datetime import datetime
from uuid import UUID

import sqlalchemy as sa

from .models import ClientSession, ConsentCourse, DataConsent
from ...extensions import db


def create_session(token_hash: str, expires_at: datetime) -> ClientSession:
    session = ClientSession(token_hash=token_hash, expires_at=expires_at)
    db.session.add(session)
    db.session.flush()
    return session


def find_session_by_token_hash(token_hash: str) -> ClientSession | None:
    return db.session.scalar(
        sa.select(ClientSession).where(ClientSession.token_hash == token_hash)
    )


def list_consents(owner_id: UUID) -> list[tuple[DataConsent, list[str]]]:
    """Consent của owner kèm phạm vi môn, sắp xếp ổn định theo category và purpose."""
    consents = db.session.scalars(
        sa.select(DataConsent)
        .where(DataConsent.client_session_id == owner_id)
        .order_by(DataConsent.data_category, DataConsent.purpose)
    ).all()
    if not consents:
        return []

    rows = db.session.execute(
        sa.select(ConsentCourse.consent_id, ConsentCourse.course_id)
        .where(ConsentCourse.consent_id.in_([consent.id for consent in consents]))
        .order_by(ConsentCourse.course_id)
    ).all()
    courses_by_consent: dict[UUID, list[str]] = {}
    for consent_id, course_id in rows:
        courses_by_consent.setdefault(consent_id, []).append(course_id)

    return [(consent, courses_by_consent.get(consent.id, [])) for consent in consents]


def find_consent(owner_id: UUID, data_category: str, purpose: str) -> DataConsent | None:
    return db.session.scalar(
        sa.select(DataConsent).where(
            DataConsent.client_session_id == owner_id,
            DataConsent.data_category == data_category,
            DataConsent.purpose == purpose,
        )
    )


def course_ids_for(consent_id: UUID) -> list[str]:
    return list(
        db.session.scalars(
            sa.select(ConsentCourse.course_id)
            .where(ConsentCourse.consent_id == consent_id)
            .order_by(ConsentCourse.course_id)
        ).all()
    )


def replace_courses(consent: DataConsent, course_ids: list[str]) -> None:
    """Đồng bộ consent_courses với scope; trigger deferred kiểm lúc commit."""
    db.session.execute(
        sa.delete(ConsentCourse).where(ConsentCourse.consent_id == consent.id)
    )
    for course_id in course_ids:
        db.session.add(ConsentCourse(consent_id=consent.id, course_id=course_id))
    db.session.flush()

