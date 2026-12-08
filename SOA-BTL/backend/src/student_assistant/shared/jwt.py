"""JWT HS256 tối giản cho lớp vận chuyển Bearer.

Chỉ dùng thư viện chuẩn để không thêm dependency vào ``pyproject.toml`` mà cả
nhóm phải cài lại. JWT ở đây KHÔNG phải nguồn sự thật về phiên: ``sub`` chỉ là
``client_session_id``, và mỗi request vẫn phải tra ``client_sessions`` để bảo
đảm thu hồi quyền có hiệu lực tức thì.
"""

import base64
import hashlib
import hmac
import json
from datetime import datetime, timezone
from uuid import UUID

ALGORITHM = "HS256"
TYPE = "JWT"
ISSUER = "ai-student-assistant"
MIN_SECRET_BYTES = 32
MAX_TOKEN_LENGTH = 4096


class JwtError(Exception):
    """JWT không hợp lệ theo một trong các điều kiện kiểm tra."""


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _signing_input(header: str, payload: str) -> bytes:
    return f"{header}.{payload}".encode("ascii")


def _sign(signing_input: bytes, secret: str) -> str:
    return _b64encode(hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest())


def secret_is_usable(secret: str | None) -> bool:
    """Secret phải đủ dài để việc ký HS256 có ý nghĩa."""
    return isinstance(secret, str) and len(secret.encode("utf-8")) >= MIN_SECRET_BYTES


def encode(
    session_id: UUID,
    expires_at: datetime,
    secret: str,
    *,
    issued_at: datetime | None = None,
) -> str:
    """Ký JWT chứa ``sub``, ``iat``, ``exp``, ``iss`` cho một phiên ứng dụng."""
    if not secret_is_usable(secret):
        raise JwtError(f"JWT secret phải dài ít nhất {MIN_SECRET_BYTES} byte.")
    issued = issued_at or datetime.now(timezone.utc)
    header = _b64encode(
        json.dumps({"alg": ALGORITHM, "typ": TYPE}, separators=(",", ":")).encode("utf-8")
    )
    payload = _b64encode(
        json.dumps(
            {
                "sub": str(session_id),
                "iss": ISSUER,
                "iat": int(issued.timestamp()),
                "exp": int(expires_at.timestamp()),
            },
            separators=(",", ":"),
        ).encode("utf-8")
    )
    signature = _sign(_signing_input(header, payload), secret)
    return f"{header}.{payload}.{signature}"


def decode(token: str, secret: str, *, now: datetime | None = None) -> dict:
    """Xác minh chữ ký, ``alg``, ``iss`` và ``exp``; sai bất kỳ điều kiện nào đều ném JwtError."""
    if not isinstance(token, str) or token.count(".") != 2 or len(token) > MAX_TOKEN_LENGTH:
        raise JwtError("JWT không đúng định dạng.")
    if not secret_is_usable(secret):
        raise JwtError("Chưa cấu hình JWT secret hợp lệ.")

    header_part, payload_part, signature = token.split(".")
    try:
        signing_input = _signing_input(header_part, payload_part)
    except UnicodeEncodeError as error:
        raise JwtError("JWT không đúng định dạng.") from error

    expected = _sign(signing_input, secret)
    if not hmac.compare_digest(expected, signature):
        raise JwtError("Chữ ký JWT không hợp lệ.")

    try:
        header = json.loads(_b64decode(header_part))
        payload = json.loads(_b64decode(payload_part))
    except (ValueError, TypeError, UnicodeDecodeError) as error:
        raise JwtError("JWT không giải mã được.") from error

    if not isinstance(header, dict) or header.get("alg") != ALGORITHM or header.get("typ") != TYPE:
        raise JwtError("Thuật toán JWT không được hỗ trợ.")
    if not isinstance(payload, dict) or payload.get("iss") != ISSUER:
        raise JwtError("JWT không thuộc ứng dụng này.")

    raw_sub = payload.get("sub")
    raw_exp = payload.get("exp")
    if not isinstance(raw_sub, str) or isinstance(raw_exp, bool) or not isinstance(raw_exp, int):
        raise JwtError("JWT thiếu trường bắt buộc.")
    if "iat" in payload and (isinstance(payload["iat"], bool) or not isinstance(payload["iat"], int)):
        raise JwtError("JWT không đúng định dạng.")

    try:
        subject = UUID(raw_sub)
    except ValueError as error:
        raise JwtError("JWT thiếu trường bắt buộc.") from error
    expires = raw_exp

    if expires <= int((now or datetime.now(timezone.utc)).timestamp()):
        raise JwtError("JWT đã hết hạn.")

    return {"session_id": subject, "expires_at": expires}
