"""Middleware giới hạn tần suất (Rate Limiting) theo cửa sổ trượt trên bộ nhớ.

Triển khai bằng thư viện chuẩn Python (thread-safe với ``threading.Lock`` và
giới hạn số khóa theo dõi để chống cạn bộ nhớ) nhằm thực thi phản hồi ``429``
``RateLimitError`` kèm header ``Retry-After`` theo đúng đặc tả OpenAPI mà không
thêm phụ thuộc ngoài vào ``pyproject.toml``.

Chính sách phân tầng trên ``/api/*``:
- ``session_create`` (``POST /api/v1/client-sessions``): giới hạn theo IP client.
- ``token_refresh`` (``POST /api/v1/client-sessions/current/token``): giới hạn theo phiên/IP.
- ``ai_workload`` (đồng bộ/tìm kiếm/tóm tắt tài liệu, gửi tin nhắn chat, tạo quiz review,
  gợi ý comment, phân tích học tập): giới hạn chặt hơn để bảo vệ tài nguyên & quota AI.
- ``general_api``: các endpoint ``/api/*`` còn lại.
"""

from collections import deque
from dataclasses import dataclass
import math
from threading import Lock
import time

from flask import Flask, current_app, g, request

from ..errors import rate_limited
from . import jwt
from .auth import AUTHORIZATION_HEADER, BEARER_PREFIX, SESSION_HEADER, hash_token, jwt_secret

DEFAULT_MAX_TRACKED_KEYS = 10_000

BUCKET_CONFIG_KEYS = {
    "session_create": "RATE_LIMIT_SESSION_CREATE_PER_MINUTE",
    "token_refresh": "RATE_LIMIT_TOKEN_REFRESH_PER_MINUTE",
    "ai_workload": "RATE_LIMIT_AI_PER_MINUTE",
    "general_api": "RATE_LIMIT_DEFAULT_PER_MINUTE",
}

BUCKET_DEFAULTS = {
    "session_create": 20,
    "token_refresh": 30,
    "ai_workload": 30,
    "general_api": 120,
}


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    bucket: str
    limit: int
    window_seconds: int
    remaining: int
    retry_after: int
    reset_epoch: int

    def response_headers(self) -> dict[str, str]:
        headers = {
            "X-RateLimit-Limit": str(self.limit),
            "X-RateLimit-Remaining": str(self.remaining),
            "X-RateLimit-Reset": str(self.reset_epoch),
        }
        if not self.allowed:
            headers["Retry-After"] = str(self.retry_after)
        return headers


class SlidingWindowRateLimiter:
    """Bộ đếm cửa sổ trượt an toàn đa luồng (Waitress threads) có giới hạn bộ nhớ."""

    def __init__(self, max_keys: int = DEFAULT_MAX_TRACKED_KEYS):
        self._max_keys = max(int(max_keys), 128)
        self._windows: dict[str, deque[float]] = {}
        self._lock = Lock()

    def reset(self) -> None:
        """Xóa toàn bộ trạng thái đếm hiện tại (phục vụ kiểm thử hoặc vận hành)."""
        with self._lock:
            self._windows.clear()

    def _evict_expired_unlocked(self, cutoff: float) -> None:
        expired_keys = [
            key
            for key, timestamps in self._windows.items()
            if not timestamps or timestamps[-1] <= cutoff
        ]
        for key in expired_keys:
            self._windows.pop(key, None)

    def check(
        self,
        *,
        bucket: str,
        subject: str,
        limit: int,
        window_seconds: int,
        now_monotonic: float | None = None,
        now_wall: float | None = None,
    ) -> RateLimitDecision:
        """Kiểm tra và ghi nhận 1 request vào cửa sổ trượt ``(bucket, subject)``."""
        mono = time.monotonic() if now_monotonic is None else now_monotonic
        wall = time.time() if now_wall is None else now_wall

        if limit <= 0 or window_seconds <= 0:
            return RateLimitDecision(
                allowed=True,
                bucket=bucket,
                limit=max(limit, 0),
                window_seconds=max(window_seconds, 0),
                remaining=max(limit, 0),
                retry_after=0,
                reset_epoch=int(wall),
            )

        storage_key = f"{bucket}:{subject}"
        cutoff = mono - window_seconds

        with self._lock:
            timestamps = self._windows.get(storage_key)
            if timestamps is not None:
                while timestamps and timestamps[0] <= cutoff:
                    timestamps.popleft()
                if not timestamps:
                    self._windows.pop(storage_key, None)
                    timestamps = None

            if timestamps is None:
                if len(self._windows) >= self._max_keys:
                    self._evict_expired_unlocked(cutoff)
                if len(self._windows) >= self._max_keys:
                    oldest_key = next(iter(self._windows), None)
                    if oldest_key is not None:
                        self._windows.pop(oldest_key, None)
                timestamps = deque()
                self._windows[storage_key] = timestamps

            if len(timestamps) >= limit:
                retry_after = max(1, math.ceil((timestamps[0] + window_seconds) - mono))
                return RateLimitDecision(
                    allowed=False,
                    bucket=bucket,
                    limit=limit,
                    window_seconds=window_seconds,
                    remaining=0,
                    retry_after=retry_after,
                    reset_epoch=int(wall + retry_after),
                )

            timestamps.append(mono)
            remaining = max(0, limit - len(timestamps))
            reset_in = max(1, math.ceil((timestamps[0] + window_seconds) - mono))
            return RateLimitDecision(
                allowed=True,
                bucket=bucket,
                limit=limit,
                window_seconds=window_seconds,
                remaining=remaining,
                retry_after=0,
                reset_epoch=int(wall + reset_in),
            )


def is_rate_limit_enabled(app: Flask) -> bool:
    """Bật mặc định ở runtime thực tế; tắt trong ``TESTING`` trừ khi bật tường minh."""
    configured = app.config.get("RATE_LIMIT_ENABLED")
    if configured is None:
        return not bool(app.testing)
    return bool(configured)


def classify_api_bucket(method: str, path: str) -> str | None:
    """Phân nhóm endpoint ``/api/*`` theo mức tiêu tốn tài nguyên và rủi ro lạm dụng."""
    if not path.startswith("/api/") or method == "OPTIONS":
        return None

    normalized = path.rstrip("/")
    if method == "POST" and normalized == "/api/v1/client-sessions":
        return "session_create"
    if method == "POST" and normalized == "/api/v1/client-sessions/current/token":
        return "token_refresh"

    if method == "GET" and normalized == "/api/v1/documents/search":
        return "ai_workload"
    if method == "POST" and (
        normalized in (
            "/api/v1/documents/sync",
            "/api/v1/documents/summarize",
            "/api/v1/quiz-reviews",
            "/api/v1/learning-analyses",
        )
        or normalized.endswith("/messages")
        or normalized.endswith("/comment-suggestions")
    ):
        return "ai_workload"

    return "general_api"


def resolve_client_ip() -> str:
    """Chỉ tin ``X-Forwarded-For`` khi đứng sau reverse proxy tin cậy đã cấu hình."""
    if current_app.config.get("RATE_LIMIT_TRUST_PROXY"):
        forwarded = (request.headers.get("X-Forwarded-For") or "").strip()
        if forwarded:
            first_hop = forwarded.split(",")[0].strip()
            if first_hop:
                return first_hop[:64]
    return (request.remote_addr or "unknown")[:64]


def resolve_rate_limit_subject(bucket: str) -> tuple[str, str, bool]:
    """Xác định định danh tính hạn mức mà không truy vấn DB và không lưu raw token.

    - ``session_create`` luôn tính theo IP.
    - JWT hợp lệ chữ ký được gắn theo ``sess:<client_session_id>`` để việc xoay/làm mới
      JWT không tạo bucket mới trốn rate limit.
    - JWT sai chữ ký/hết hạn hoặc request thiếu token được gom theo ``ip:<client_ip>``
      để chặn brute-force token ngẫu nhiên trước khi chạm tới PostgreSQL.
    - ``X-Session-Token`` opaque được băm SHA-256 (``tok:<digest>``) kèm ngưỡng trần
      chống xoay token giả theo IP (``uses_opaque=True``).
    """
    ip = resolve_client_ip()
    if bucket == "session_create":
        return f"ip:{ip}", ip, False

    authorization = (request.headers.get(AUTHORIZATION_HEADER) or "").strip()
    legacy = (request.headers.get(SESSION_HEADER) or "").strip()

    token = ""
    if authorization:
        if authorization.lower().startswith(BEARER_PREFIX):
            candidate = authorization[len(BEARER_PREFIX):].strip()
            if candidate and (not legacy or legacy == candidate):
                token = candidate
    elif legacy:
        token = legacy

    if not token or len(token) > jwt.MAX_TOKEN_LENGTH:
        return f"ip:{ip}", ip, False

    secret = jwt_secret()
    if secret is not None and token.count(".") == 2:
        try:
            claims = jwt.decode(token, secret)
        except jwt.JwtError:
            return f"ip:{ip}", ip, False
        return f"sess:{claims['session_id']}", ip, False

    try:
        digest = hash_token(token)[:32]
    except UnicodeEncodeError:
        return f"ip:{ip}", ip, False
    return f"tok:{digest}", ip, True


def register_rate_limiter(app: Flask) -> SlidingWindowRateLimiter:
    """Gắn middleware kiểm tra hạn mức trước khi vào blueprint nghiệp vụ."""
    limiter = SlidingWindowRateLimiter()
    app.extensions["rate_limiter"] = limiter

    @app.before_request
    def enforce_rate_limit():
        if not is_rate_limit_enabled(current_app):
            return None

        bucket = classify_api_bucket(request.method, request.path)
        if bucket is None:
            return None

        config_key = BUCKET_CONFIG_KEYS[bucket]
        raw_limit = current_app.config.get(config_key)
        limit = BUCKET_DEFAULTS[bucket] if raw_limit is None else int(raw_limit)
        raw_window = current_app.config.get("RATE_LIMIT_WINDOW_SECONDS")
        window_seconds = 60 if raw_window is None else int(raw_window)
        if limit <= 0 or window_seconds <= 0:
            return None

        subject, ip, uses_opaque = resolve_rate_limit_subject(bucket)

        # Chống kẻ tấn công xoay hàng loạt X-Session-Token ngẫu nhiên từ cùng một IP.
        if uses_opaque:
            ip_ceiling = max(limit * 3, 180)
            burst_decision = limiter.check(
                bucket=f"{bucket}_ip_guard",
                subject=f"ip:{ip}",
                limit=ip_ceiling,
                window_seconds=window_seconds,
            )
            if not burst_decision.allowed:
                g.rate_limit_decision = burst_decision
                raise rate_limited(
                    retry_after=burst_decision.retry_after,
                    details={
                        "bucket": bucket,
                        "limit": burst_decision.limit,
                        "window_seconds": window_seconds,
                        "retry_after_seconds": burst_decision.retry_after,
                    },
                    headers=burst_decision.response_headers(),
                )

        decision = limiter.check(
            bucket=bucket,
            subject=subject,
            limit=limit,
            window_seconds=window_seconds,
        )
        g.rate_limit_decision = decision
        if not decision.allowed:
            raise rate_limited(
                retry_after=decision.retry_after,
                details={
                    "bucket": bucket,
                    "limit": decision.limit,
                    "window_seconds": window_seconds,
                    "retry_after_seconds": decision.retry_after,
                },
                headers=decision.response_headers(),
            )
        return None

    @app.after_request
    def attach_rate_limit_headers(response):
        decision: RateLimitDecision | None = getattr(g, "rate_limit_decision", None)
        if decision is not None:
            for header_name, header_value in decision.response_headers().items():
                response.headers.setdefault(header_name, header_value)
        return response

    return limiter
