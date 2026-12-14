"""Định dạng lỗi chung theo ErrorResponse của đặc tả OpenAPI."""

from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException


class ApiError(Exception):
    """Lỗi nghiệp vụ trả về cho client theo schema ErrorResponse."""

    def __init__(
        self,
        status_code: int,
        error_code: str,
        message: str,
        details=None,
        headers: dict[str, str] | None = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.message = message
        self.details = details
        self.headers = dict(headers) if headers else {}

    def to_response(self):
        response = jsonify(
            {"error_code": self.error_code, "message": self.message, "details": self.details}
        )
        response.status_code = self.status_code
        if self.status_code == 401:
            response.headers.setdefault("WWW-Authenticate", "Bearer, X-Session-Token")
        for key, value in self.headers.items():
            response.headers[key] = str(value)
        return response


def bad_request(message: str, details=None) -> ApiError:
    return ApiError(400, "BAD_REQUEST", message, details)


def unauthorized(
    message: str = "Thiếu, sai, hết hạn hoặc bị thu hồi token phiên (Bearer hoặc X-Session-Token).",
    details=None,
) -> ApiError:
    return ApiError(401, "UNAUTHORIZED", message, details)


def forbidden(message: str, details=None) -> ApiError:
    return ApiError(403, "FORBIDDEN", message, details)


def not_found(message: str, details=None) -> ApiError:
    return ApiError(404, "NOT_FOUND", message, details)


def conflict(message: str, details=None) -> ApiError:
    return ApiError(409, "CONFLICT", message, details)


def unprocessable(error_code: str, message: str, details=None) -> ApiError:
    return ApiError(422, error_code, message, details)


def service_unavailable(
    message: str = "Dịch vụ phụ thuộc tạm thời không khả dụng.", details=None
) -> ApiError:
    return ApiError(503, "SERVICE_UNAVAILABLE", message, details)


def rate_limited(
    message: str = "Vượt giới hạn tần suất gửi yêu cầu. Vui lòng thử lại sau.",
    *,
    retry_after: int | None = None,
    details=None,
    headers: dict[str, str] | None = None,
) -> ApiError:
    merged_headers = dict(headers) if headers else {}
    if retry_after is not None:
        merged_headers["Retry-After"] = str(max(int(retry_after), 0))
    return ApiError(429, "RATE_LIMITED", message, details, headers=merged_headers)


HTTP_ERROR_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    406: "NOT_ACCEPTABLE",
    409: "CONFLICT",
    413: "REQUEST_TOO_LARGE",
    415: "UNSUPPORTED_MEDIA_TYPE",
    422: "UNPROCESSABLE_ENTITY",
    429: "RATE_LIMITED",
}


def register_error_handlers(app: Flask) -> None:
    """Gắn handler lỗi chung để mọi phản hồi lỗi có cùng một cấu trúc."""

    @app.errorhandler(ApiError)
    def handle_api_error(error: ApiError):
        return error.to_response()

    @app.errorhandler(HTTPException)
    def handle_http_exception(error: HTTPException):
        status_code = error.code or 500
        response = jsonify(
            {
                "error_code": HTTP_ERROR_CODES.get(status_code, "INTERNAL_ERROR"),
                "message": error.description or error.name or "Lỗi HTTP",
                "details": None,
            }
        )
        response.status_code = status_code
        if status_code == 401:
            response.headers["WWW-Authenticate"] = "Bearer, X-Session-Token"
        return response

    @app.errorhandler(Exception)
    def handle_unexpected_error(error: Exception):
        app.logger.exception("Unhandled error", exc_info=error)
        return ApiError(500, "INTERNAL_ERROR", "Lỗi máy chủ không xác định").to_response()
