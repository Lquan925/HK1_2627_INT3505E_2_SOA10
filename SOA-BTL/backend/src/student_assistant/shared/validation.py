"""Kiểm tra dữ liệu dùng chung cho các API.

Thiếu trường bắt buộc hoặc sai kiểu là lỗi cú pháp, trả 400. Dữ liệu đúng cấu
trúc nhưng vi phạm quy tắc nghiệp vụ do từng module quyết định và trả 422.
"""

from flask import request

from ..errors import bad_request

_MISSING = object()


def json_object() -> dict:
    """Đọc body JSON dạng object; body thiếu hoặc sai kiểu trả 400."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise bad_request("Body phải là JSON object.")
    return body


def required(body: dict, field: str):
    """Lấy trường bắt buộc; thiếu trường trả 400."""
    value = body.get(field, _MISSING)
    if value is _MISSING:
        raise bad_request(f"Thiếu trường bắt buộc '{field}'.", {"missing_fields": [field]})
    return value


def require_string(body: dict, field: str, min_length: int = 1) -> str:
    value = required(body, field)
    if not isinstance(value, str) or len(value) < min_length:
        raise bad_request(f"Trường '{field}' phải là chuỗi tối thiểu {min_length} ký tự.")
    return value


def require_bool(body: dict, field: str) -> bool:
    value = required(body, field)
    if not isinstance(value, bool):
        raise bad_request(f"Trường '{field}' phải là boolean.")
    return value


def require_enum(body: dict, field: str, allowed) -> str:
    value = required(body, field)
    if not isinstance(value, str) or value not in allowed:
        raise bad_request(
            f"Trường '{field}' phải là một trong {list(allowed)}.",
            {"invalid_fields": [field]},
        )
    return value


def optional_string_array(body: dict, field: str) -> list[str] | None:
    """Mảng chuỗi tùy chọn; null coi như không gửi."""
    value = body.get(field, _MISSING)
    if value is _MISSING or value is None:
        return None
    if not isinstance(value, list) or not all(
        isinstance(item, str) and item.strip() for item in value
    ):
        raise bad_request(f"Trường '{field}' phải là mảng chuỗi không rỗng.")
    return value

