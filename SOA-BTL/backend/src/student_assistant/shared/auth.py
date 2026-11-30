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
    if not token:
        return None
    session = db.session.scalar(
        sa.select(ClientSession).where(ClientSession.token_hash == hash_token(token))
    )
    if session is None or session.revoked_at is not None:
        return None
    if session.expires_at <= _utcnow():
        return None
    return session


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


def has_consent(
    owner_id: UUID,
    data_category: str,
    purpose: str,
    course_id: str | None = None,
) -> bool:
    """Kiểm tra consent còn hiệu lực cho đúng mục đích và phạm vi môn."""
    consent = db.session.scalar(
        sa.select(DataConsent).where(
            DataConsent.client_session_id == owner_id,
            DataConsent.data_category == data_category,
            DataConsent.purpose == purpose,
            DataConsent.is_granted.is_(True),
        )
    )
    if consent is None:
        return False
    if course_id is None:
        return True
    if consent.scope_type == "ALL_AUTHORIZED_COURSES":
        return True
    return db.session.scalar(
        sa.select(sa.func.count()).select_from(ConsentCourse).where(
            ConsentCourse.consent_id == consent.id,
            ConsentCourse.course_id == course_id,
        )
    ) > 0


def require_consent(owner_id: UUID, data_category: str, purpose: str, course_id: str | None = None) -> None:
    """Raise 403 khi phiên chưa cấp consent phù hợp cho mục đích và môn."""
    if not has_consent(owner_id, data_category, purpose, course_id):
        raise forbidden(
            "Chưa có consent phù hợp cho mục đích và phạm vi yêu cầu.",
            {"data_category": data_category, "purpose": purpose, "course_id": course_id},
        )
