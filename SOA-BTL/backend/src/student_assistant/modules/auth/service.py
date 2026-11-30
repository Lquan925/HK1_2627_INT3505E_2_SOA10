"""Nghiệp vụ phiên Extension ẩn danh và consent sử dụng dữ liệu Portal (UC02)."""

import os
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from . import repository
from .models import ClientSession, DataConsent
from ...errors import unprocessable
from ...extensions import db
from ...shared.auth import hash_token

DEFAULT_SESSION_TTL_SECONDS = 30 * 24 * 60 * 60
TOKEN_BYTES = 32


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _session_ttl() -> timedelta:
    raw = os.getenv("CLIENT_SESSION_TTL_SECONDS", "")
    try:
        seconds = int(raw) if raw else DEFAULT_SESSION_TTL_SECONDS
    except ValueError:
        seconds = DEFAULT_SESSION_TTL_SECONDS
    return timedelta(seconds=max(seconds, 60))


def create_client_session() -> tuple[ClientSession, str]:
    """Cấp token ngẫu nhiên mới; chỉ hash được lưu trong database."""
    token = secrets.token_urlsafe(TOKEN_BYTES)
    session = repository.create_session(hash_token(token), _utcnow() + _session_ttl())
    db.session.commit()
    return session, token


def revoke_session(session: ClientSession) -> None:
    """Thu hồi phiên hiện tại; token cũ không còn dùng được."""
    if session.revoked_at is None:
        session.revoked_at = _utcnow()
        db.session.commit()


def list_consents(owner_id: UUID) -> list[tuple[DataConsent, list[str]]]:
    return repository.list_consents(owner_id)


def update_consent(owner_id: UUID, payload: dict) -> tuple[DataConsent, list[str]]:
    """Cấp, thay đổi phạm vi hoặc thu hồi consent theo category và purpose.

    Consent và danh sách môn được ghi trong cùng transaction vì ràng buộc
    consent/scope là deferred trigger kiểm tra lúc commit.
    """
    consent = repository.find_consent(owner_id, payload["data_category"], payload["purpose"])
    now = _utcnow()

    if consent is None:
        consent = DataConsent(
            client_session_id=owner_id,
            data_category=payload["data_category"],
            purpose=payload["purpose"],
            is_granted=payload["is_granted"],
            scope_type=payload["scope_type"],
            updated_at=now,
            granted_at=now if payload["is_granted"] else None,
            revoked_at=None if payload["is_granted"] else now,
        )
        db.session.add(consent)
        db.session.flush()
    else:
        consent.is_granted = payload["is_granted"]
        consent.scope_type = payload["scope_type"]
        consent.updated_at = now
        if payload["is_granted"]:
            if consent.granted_at is None:
                consent.granted_at = now
            consent.revoked_at = None
        else:
            consent.revoked_at = now
        db.session.flush()

    repository.replace_courses(consent, payload["course_ids"])

    try:
        db.session.commit()
    except IntegrityError as error:
        db.session.rollback()
        raise unprocessable(
            "CONSENT_SCOPE_INVALID",
            "Phạm vi consent không hợp lệ với dữ liệu đã gửi.",
            {"data_category": payload["data_category"], "purpose": payload["purpose"]},
        ) from error

    return consent, repository.course_ids_for(consent.id)

