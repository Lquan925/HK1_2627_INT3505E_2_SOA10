"""HTTP Security Headers và chính sách chống lưu đệm dữ liệu nhạy cảm cho API."""

from flask import Flask, request


def register_security_headers(app: Flask) -> None:
    """Đính kèm các header bảo vệ phản hồi HTTP theo nguyên tắc Defense-in-Depth."""

    @app.after_request
    def attach_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )

        # Mọi phản hồi /api/* có thể chứa token phiên, JWT hoặc dữ liệu học tập riêng tư.
        if request.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
            response.headers.setdefault("Pragma", "no-cache")

        if response.status_code == 401:
            if request.path.startswith("/api/v2/"):
                response.headers.setdefault("WWW-Authenticate", "Bearer")
            else:
                response.headers.setdefault("WWW-Authenticate", "Bearer, X-Session-Token")

        return response
