"""Xác thực phiên Extension và kiểm tra consent dùng chung cho các module.

Token phiên là chuỗi ngẫu nhiên do Backend cấp; chỉ hash SHA-256 được lưu. Mọi
truy vấn dữ liệu phải lọc theo owner của phiên hiện tại.

Hai định dạng vận chuyển được chấp nhận song song:

- ``Authorization: Bearer <JWT>`` — JWT HS256 ngắn hạn, ``sub`` là session id.
- ``X-Session-Token: <opaque token>`` — token gốc, vẫn giữ để tương thích.

JWT không thay thế việc kiểm tra phiên trong database: sau khi xác minh chữ ký,
``find_active_session_by_id`` vẫn loại phiên đã thu hồi hoặc hết hạn.
"""

from datetime import datetime, timedelta, timezone
from functools import wraps
from hashlib import sha256
from uuid import UUID

import sqlalchemy as sa
from flask import current_app, g, request

from ..errors import ApiError, bad_request, forbidden, unauthorized
from ..extensions import db
from ..modules.auth.models import ClientSession, ConsentCourse, DataConsent
from . import jwt

SESSION_HEADER = "X-Session-Token"
AUTHORIZATION_HEADER = "Authorization"
BEARER_PREFIX = "bearer "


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
    return find_active_session_by_id(owner_id) is not None


def find_active_session_by_id(owner_id: UUID) -> ClientSession | None:
    """Phiên còn hiệu lực theo id; dùng cho JWT sau khi xác minh chữ ký."""
    if not isinstance(owner_id, UUID):
        return None
    return db.session.scalar(sa.select(ClientSession).where(
        ClientSession.id == owner_id,
        ClientSession.revoked_at.is_(None),
        ClientSession.expires_at > _utcnow(),
    ).execution_options(populate_existing=True))


def jwt_secret() -> str | None:
    """Secret dùng ký JWT; chỉ bật Bearer khi secret đủ dài."""
    secret = current_app.config.get("JWT_SECRET")
    return secret if jwt.secret_is_usable(secret) else None


def bearer_enabled() -> bool:
    return jwt_secret() is not None


def read_session_token() -> str | None:
    """Chọn token từ ``Authorization: Bearer`` hoặc ``X-Session-Token``.

    Gửi cả hai header với giá trị khác nhau (hoặc ``Authorization`` sai định dạng
    đi kèm ``X-Session-Token``) là mập mờ, nên bị từ chối thay vì đoán ý client.
    """
    authorization = (request.headers.get(AUTHORIZATION_HEADER) or "").strip()
    legacy = (request.headers.get(SESSION_HEADER) or "").strip()
    bearer = ""
    if authorization:
        if authorization.lower().startswith(BEARER_PREFIX):
            bearer = authorization[len(BEARER_PREFIX):].strip()
        if not bearer:
            if legacy:
                raise bad_request(
                    "Header Authorization không hợp lệ khi gửi kèm X-Session-Token.",
                    {"error": "AMBIGUOUS_SESSION_TOKEN"},
                )
            return None

    if bearer and legacy and bearer != legacy:
        raise bad_request(
            "Chỉ gửi một trong Authorization: Bearer hoặc X-Session-Token, không gửi hai giá trị khác nhau.",
            {"error": "AMBIGUOUS_SESSION_TOKEN"},
        )
    return bearer or legacy or None


def read_bearer_token() -> str | None:
    """Đọc riêng ``Authorization: Bearer <token>`` cho API v2 (bỏ ``X-Session-Token``)."""
    legacy = (request.headers.get(SESSION_HEADER) or "").strip()
    if legacy:
        raise ApiError(
            401,
            "LEGACY_AUTH_NOT_SUPPORTED",
            "API v2 không còn hỗ trợ header X-Session-Token. Vui lòng sử dụng Authorization: Bearer <JWT>.",
            {"accepted_header": "Authorization: Bearer <JWT>"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    authorization = (request.headers.get(AUTHORIZATION_HEADER) or "").strip()
    if not authorization or not authorization.lower().startswith(BEARER_PREFIX):
        return None
    token = authorization[len(BEARER_PREFIX):].strip()
    return token or None


def resolve_session(token: str | None) -> ClientSession | None:
    """Xác định phiên từ JWT hoặc token opaque; cả hai đều phải còn hiệu lực trong DB."""
    if not isinstance(token, str) or not token or len(token) > jwt.MAX_TOKEN_LENGTH:
        return None
    secret = jwt_secret()
    if secret is not None and token.count(".") == 2:
        try:
            claims = jwt.decode(token, secret)
        except jwt.JwtError:
            return None
        return find_active_session_by_id(claims["session_id"])
    return find_active_session(token)


def issue_access_token_details(session: ClientSession) -> tuple[str, datetime] | None:
    """Cấp JWT ngắn hạn cùng mốc hết hạn thực tế; ``None`` khi chưa cấu hình secret."""
    secret = jwt_secret()
    if secret is None:
        return None
    ttl_seconds = int(current_app.config.get("JWT_TTL_SECONDS") or 900)
    session_expiry = session.expires_at
    if session_expiry.tzinfo is None:
        # SQLite không giữ offset; giá trị lưu theo UTC như ``_utcnow``.
        session_expiry = session_expiry.replace(tzinfo=timezone.utc)
    expires_at = min(
        session_expiry,
        _utcnow().replace(microsecond=0) + timedelta(seconds=max(ttl_seconds, 60)),
    )
    return jwt.encode(session.id, expires_at, secret), expires_at


def issue_access_token(session: ClientSession) -> str | None:
    """JWT ngắn hạn cho cùng phiên; ``None`` khi chưa cấu hình secret."""
    issued = issue_access_token_details(session)
    return None if issued is None else issued[0]


def require_session(view):
    """Chặn request thiếu token hợp lệ và gắn phiên hiện tại vào ``g``."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        session = resolve_session(read_session_token())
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
