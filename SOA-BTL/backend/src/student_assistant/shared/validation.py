"""Kiểm tra dữ liệu dùng chung cho các API.

Thiếu trường bắt buộc hoặc sai kiểu là lỗi cú pháp, trả 400. Payload vượt ngưỡng
kích thước cho phép trả 413. Dữ liệu đúng cấu trúc nhưng vi phạm quy tắc nghiệp
vụ do từng module quyết định và trả 422.
"""

from flask import request

from ..errors import bad_request

_MISSING = object()
DEFAULT_MAX_JSON_BYTES = 512 * 1024


def json_object(max_bytes: int = DEFAULT_MAX_JSON_BYTES) -> dict:
    """Đọc body JSON dạng object có giới hạn kích thước; sai kiểu trả 400, quá lớn trả 413."""
    if max_bytes and request.max_content_length is None:
        request.max_content_length = max_bytes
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


def require_string(
    body: dict,
    field: str,
    min_length: int = 1,
    max_length: int | None = 8000,
) -> str:
    value = required(body, field)
    if not isinstance(value, str) or len(value) < min_length:
        raise bad_request(f"Trường '{field}' phải là chuỗi tối thiểu {min_length} ký tự.")
    if "\x00" in value:
        raise bad_request(
            f"Trường '{field}' chứa ký tự điều khiển NUL không hợp lệ.",
            {"invalid_fields": [field]},
        )
    if max_length is not None and len(value) > max_length:
        raise bad_request(
            f"Trường '{field}' vượt quá giới hạn {max_length} ký tự.",
            {"invalid_fields": [field]},
        )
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


def optional_string_array(
    body: dict,
    field: str,
    *,
    max_items: int = 200,
    max_item_length: int = 255,
) -> list[str] | None:
    """Mảng chuỗi tùy chọn có giới hạn số phần tử và độ dài; null coi như không gửi."""
    value = body.get(field, _MISSING)
    if value is _MISSING or value is None:
        return None
    if not isinstance(value, list) or len(value) > max_items:
        raise bad_request(
            f"Trường '{field}' phải là mảng chuỗi tối đa {max_items} phần tử.",
            {"invalid_fields": [field]},
        )
    if not all(
        isinstance(item, str)
        and item.strip()
        and "\x00" not in item
        and len(item) <= max_item_length
        for item in value
    ):
        raise bad_request(
            f"Trường '{field}' phải là mảng chuỗi hợp lệ, không rỗng và tối đa {max_item_length} ký tự mỗi mục.",
            {"invalid_fields": [field]},
        )
    return value
