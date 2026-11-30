"""Xác thực phiên Extension và kiểm tra consent dùng chung cho các module.

Token phiên là chuỗi ngẫu nhiên do Backend cấp; chỉ hash SHA-256 được lưu. Mọi
truy vấn dữ liệu phải lọc theo owner của phiên hiện tại.
"""

from datetime import datetime, timezone
from functools import wraps
from hashlib import sha256
from uuid import UUID

import sqlalchemy as sa
from flask import g, request

from ..errors import forbidden, unauthorized
from ..extensions import db
from ..modules.auth.models import ClientSession, ConsentCourse, DataConsent

SESSION_HEADER = "X-Session-Token"


def hash_token(token: str) -> str:
    """Băm token để lưu và tra cứu; không lưu plaintext."""
    return sha256(token.encode("utf-8")).hexdigest()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def find_active_session(token: str) -> ClientSession | None:
    """Trả phiên còn hiệu quả với token; hết hạn hoặc đã thu hồi coi như không có."""
    if not isinstance(token, str) or not token.strip() or len(token) > 4096:
        return None
    token = token.strip()
    try:
        digest = hash_token(token)
    except UnicodeEncodeError:
        return None
    # SQL checks avoid naive/aware datetime comparisons on SQLite. Refresh the
    # entity too, so a previously loaded ORM instance cannot hide a revocation.
    return db.session.scalar(sa.select(ClientSession).where(
        ClientSession.token_hash == digest,
        ClientSession.revoked_at.is_(None),
        ClientSession.expires_at > _utcnow(),
    ).execution_options(populate_existing=True))


def is_active_session(owner_id: UUID) -> bool:
    """Recheck expiry/revocation in SQL after a provider or source-access call."""
    if not isinstance(owner_id, UUID):
        return False
    return db.session.scalar(sa.select(ClientSession.id).where(
        ClientSession.id == owner_id,
        ClientSession.revoked_at.is_(None),
        ClientSession.expires_at > _utcnow(),
    )) is not None


def require_session(view):
    """Chặn request thiếu token hợp lệ và gắn phiên hiện tại vào ``g``."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        token = request.headers.get(SESSION_HEADER, "").strip()
        session = find_active_session(token)
        if session is None:
            raise unauthorized()
        g.client_session = session
        g.owner_id = session.id
        return view(*args, **kwargs)

    return wrapper


def current_owner_id() -> UUID:
    """Owner của request hiện tại do ``require_session`` gắn vào."""
    return g.owner_id


def consent_clause(
    owner_id: UUID,
    data_category: str,
    purpose: str | None,
    course_id=None,
):
    """SQL EXISTS for live consent; accepts a course value or outer SQL column.

    ALL_AUTHORIZED_COURSES expresses consent only, never Portal membership.
    None purpose matches any granted purpose in the requested data category.
    """
    conditions = [
        DataConsent.client_session_id == owner_id,
        DataConsent.data_category == data_category,
        DataConsent.is_granted.is_(True),
        DataConsent.revoked_at.is_(None),
        DataConsent.granted_at.is_not(None),
    ]
    if purpose is not None:
        conditions.append(DataConsent.purpose == purpose)
    if course_id is not None:
        selected_course = sa.select(1).select_from(ConsentCourse).where(
            ConsentCourse.consent_id == DataConsent.id,
            ConsentCourse.course_id == course_id,
        ).correlate_except(ConsentCourse).exists()
        conditions.append(sa.or_(
            DataConsent.scope_type == "ALL_AUTHORIZED_COURSES",
            sa.and_(DataConsent.scope_type == "SELECTED_COURSES", selected_course),
        ))
    return sa.select(1).select_from(DataConsent).where(*conditions).correlate_except(DataConsent).exists()


def has_consent(
    owner_id: UUID,
    data_category: str,
    purpose: str,
    course_id: str | None = None,
) -> bool:
    """Kiểm tra consent hiện hành bằng cùng biểu thức SQL mà Chat sử dụng."""
    return db.session.scalar(sa.select(consent_clause(owner_id, data_category, purpose, course_id))) is True


def require_consent(owner_id: UUID, data_category: str, purpose: str, course_id: str | None = None) -> None:
    """Raise 403 khi phiên chưa cấp consent phù hợp cho mục đích và môn."""
    if not has_consent(owner_id, data_category, purpose, course_id):
        raise forbidden(
            "Chưa có consent phù hợp cho mục đích và phạm vi yêu cầu.",
            {"data_category": data_category, "purpose": purpose, "course_id": course_id},
        )
