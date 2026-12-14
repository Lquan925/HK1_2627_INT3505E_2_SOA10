"""Cấu hình ghi log kiểm toán bảo mật (Audit Logging) và lọc bí mật tự động.

Nguyên tắc an toàn:
- Chỉ ghi siêu dữ liệu vận hành/kiểm toán (``timestamp``, ``event``, ``request_id``,
  ``method``, ``path``, ``status_code``, ``latency_ms``, ``client_session_id``,
  ``error_code``).
- Tuyệt đối không ghi ``Authorization``, ``X-Session-Token``, JWT, API key
  (Gemini/OpenAI), mật khẩu DB, query string nhạy cảm hay nội dung tài liệu/bài làm.
- Mọi bản ghi đi qua ``app.logger`` và ``student_assistant.audit`` đều được quét qua
  ``SecretRedactingFilter`` và làm sạch ký tự điều khiển chống Log Injection (CRLF).
"""

from collections.abc import Iterable
from datetime import datetime, timezone
import json
import logging
import os
import re
import time
from uuid import uuid4

from flask import Flask, current_app, g, request
from sqlalchemy.engine import make_url

AUDIT_LOGGER_NAME = "student_assistant.audit"
REQUEST_ID_HEADER = "X-Request-ID"
_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")

_REDACTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Header hoặc chuỗi Authorization: Bearer <token>
    (re.compile(r"(?i)(\bAuthorization\s*[:=]\s*Bearer\s+)[^\s,;\"'\}]+"), r"\1[REDACTED]"),
    # Header X-Session-Token / x-goog-api-key
    (re.compile(r"(?i)(\bX-Session-Token\s*[:=]\s*)[^\s,;\"'\}]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(\bx-goog-api-key\s*[:=]\s*)[^\s,;\"'\}]+"), r"\1[REDACTED]"),
    # Chuỗi JWT 3 phần chuẩn Base64URL (eyJ...eyJ...sig)
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
        "[REDACTED_JWT]",
    ),
    # Chuỗi Bearer đứng độc lập kèm token dài >= 16 ký tự
    (re.compile(r"(?i)(\bBearer\s+)[A-Za-z0-9._~+/-]{16,}=*"), r"\1[REDACTED]"),
    # Các khóa JSON / key-value chứa token hoặc secret
    (
        re.compile(
            r"(?i)([\"']?(?:session_token|access_token|refresh_token|api_key|"
            r"gemini_api_key|llm_api_key|embedding_api_key|jwt_secret|secret_key|"
            r"password|db_password)[\"']?\s*[:=]\s*[\"'])([^\"']+)([\"'])"
        ),
        r"\1[REDACTED]\3",
    ),
    # Định dạng API key phổ biến của Google/Gemini và OpenAI
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"), "[REDACTED_API_KEY]"),
    # Mật khẩu nằm trong chuỗi kết nối cơ sở dữ liệu
    (
        re.compile(r"((?:postgresql|postgres|mysql|redis)(?:\+[a-z0-9_]+)?://[^:\s/@]+:)([^@\s]+)(@)"),
        r"\1[REDACTED]\3",
    ),
)


def sanitize_log_field(value: object, max_length: int = 256) -> str:
    """Loại bỏ ký tự xuống dòng/điều khiển để ngăn tấn công Log Injection (CRLF)."""
    cleaned = _CONTROL_CHARS_RE.sub(" ", str(value)).strip()
    if len(cleaned) > max_length:
        return cleaned[:max_length]
    return cleaned


def redact_secrets(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """Ẩn toàn bộ token, JWT, API key và các giá trị bí mật cấu hình trong chuỗi log."""
    if not isinstance(text, str) or not text:
        return ""

    redacted = text
    candidates = sorted(
        {
            secret.strip()
            for secret in extra_secrets
            if isinstance(secret, str) and len(secret.strip()) >= 8
        },
        key=len,
        reverse=True,
    )
    for secret in candidates:
        redacted = redacted.replace(secret, "[REDACTED]")

    for pattern, replacement in _REDACTION_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def _collect_configured_secrets(app: Flask) -> tuple[str, ...]:
    values: list[str] = []
    for key in ("SECRET_KEY", "JWT_SECRET", "LLM_API_KEY", "EMBEDDING_API_KEY"):
        raw = app.config.get(key)
        if isinstance(raw, str) and len(raw.strip()) >= 8:
            values.append(raw.strip())

    for env_name in ("GEMINI_API_KEY", "DB_PASSWORD"):
        env_val = os.getenv(env_name, "").strip()
        if len(env_val) >= 8:
            values.append(env_val)

    db_uri = app.config.get("SQLALCHEMY_DATABASE_URI")
    if db_uri:
        try:
            parsed = make_url(db_uri)
            if parsed.password and len(parsed.password) >= 8:
                values.append(parsed.password)
        except Exception:
            pass

    return tuple(dict.fromkeys(values))


class SecretRedactingFilter(logging.Filter):
    """Bộ lọc chuẩn của ``logging`` giúp che giấu bí mật trước khi xuất ra handler."""

    def __init__(self, extra_secrets: Iterable[str] = ()):
        super().__init__()
        self._extra_secrets = tuple(extra_secrets)

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            record.msg = redact_secrets(rendered, self._extra_secrets)
            record.args = ()
        except Exception:
            record.msg = redact_secrets(str(record.msg), self._extra_secrets)
            record.args = ()

        if record.exc_text:
            record.exc_text = redact_secrets(record.exc_text, self._extra_secrets)
        return True


def _install_redacting_filter(logger: logging.Logger, extra_secrets: tuple[str, ...]) -> None:
    logger.filters = [
        existing for existing in logger.filters if not isinstance(existing, SecretRedactingFilter)
    ]
    logger.addFilter(SecretRedactingFilter(extra_secrets))


def is_audit_log_enabled(app: Flask) -> bool:
    """Bật mặc định ở runtime thực tế; tắt trong ``TESTING`` trừ khi bật tường minh."""
    configured = app.config.get("AUDIT_LOG_ENABLED")
    if configured is None:
        return not bool(app.testing)
    return bool(configured)


def classify_audit_event(method: str, path: str, status_code: int) -> str:
    """Phân loại sự kiện kiểm toán bảo mật để dễ lọc và cảnh báo khi vận hành."""
    if status_code == 401:
        return "AUTH_UNAUTHORIZED"
    if status_code == 403:
        return "AUTH_FORBIDDEN"
    if status_code == 429:
        return "RATE_LIMITED"
    if status_code >= 500:
        return "API_SERVER_ERROR"

    normalized = path.rstrip("/")
    if method == "POST" and normalized == "/api/v1/client-sessions" and status_code == 201:
        return "AUTH_SESSION_CREATED"
    if method == "POST" and normalized == "/api/v1/client-sessions/current/token" and status_code == 200:
        return "AUTH_TOKEN_REFRESHED"
    if method == "DELETE" and normalized == "/api/v1/client-sessions/current" and status_code == 204:
        return "AUTH_SESSION_REVOKED"
    if method == "PUT" and normalized == "/api/v1/consents" and status_code == 200:
        return "CONSENT_UPDATED"
    if status_code >= 400:
        return "API_CLIENT_ERROR"
    return "API_REQUEST"


def resolve_request_id(incoming: str | None) -> str:
    """Tái sử dụng X-Request-ID hợp lệ từ client/gateway hoặc sinh UUID mới an toàn."""
    if isinstance(incoming, str):
        candidate = incoming.strip()
        if _SAFE_REQUEST_ID_RE.fullmatch(candidate):
            return candidate
    return uuid4().hex


def configure_logging(app: Flask) -> logging.Logger:
    """Gắn bộ lọc ẩn bí mật, sinh ``X-Request-ID`` và ghi JSON audit log cho ``/api/*``."""
    extra_secrets = _collect_configured_secrets(app)
    _install_redacting_filter(app.logger, extra_secrets)

    audit_logger = logging.getLogger(AUDIT_LOGGER_NAME)
    if not any(getattr(h, "_student_assistant_audit", False) for h in audit_logger.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        handler._student_assistant_audit = True  # type: ignore[attr-defined]
        audit_logger.addHandler(handler)
    # Tắt propagate ở runtime thật để Waitress/root logger không in trùng dòng JSON.
    audit_logger.propagate = bool(app.testing)
    if audit_logger.level == logging.NOTSET:
        audit_logger.setLevel(logging.INFO)
    _install_redacting_filter(audit_logger, extra_secrets)

    @app.before_request
    def start_request_context():
        g.request_started_at = time.perf_counter()
        g.request_id = resolve_request_id(request.headers.get(REQUEST_ID_HEADER))

    @app.after_request
    def log_audit_and_attach_request_id(response):
        request_id = getattr(g, "request_id", None) or uuid4().hex
        response.headers.setdefault(REQUEST_ID_HEADER, request_id)

        if not request.path.startswith("/api/") or not is_audit_log_enabled(current_app):
            return response

        started_at = getattr(g, "request_started_at", None)
        latency_ms = (
            round((time.perf_counter() - started_at) * 1000, 2)
            if isinstance(started_at, (int, float))
            else 0.0
        )

        owner = getattr(g, "owner_id", None) or getattr(g, "client_session_id", None)
        error_code = None
        if response.status_code >= 400 and response.is_json and not response.direct_passthrough:
            body = response.get_json(silent=True)
            if isinstance(body, dict) and isinstance(body.get("error_code"), str):
                error_code = sanitize_log_field(body["error_code"], 100)

        event = classify_audit_event(request.method, request.path, response.status_code)
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": event,
            "request_id": request_id,
            "method": sanitize_log_field(request.method, 16),
            "path": sanitize_log_field(request.path, 256),
            "status_code": int(response.status_code),
            "latency_ms": latency_ms,
            "client_session_id": str(owner) if owner is not None else None,
            "error_code": error_code,
        }
        serialized = json.dumps(entry, ensure_ascii=False)
        if response.status_code >= 500:
            audit_logger.error(serialized)
        elif response.status_code in (401, 403, 429):
            audit_logger.warning(serialized)
        else:
            audit_logger.info(serialized)

        return response

    return audit_logger
