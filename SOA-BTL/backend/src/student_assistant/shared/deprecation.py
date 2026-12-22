"""Cơ chế API Deprecation chuẩn RFC 8594 / RFC 9745 và ghi log theo dõi migration.

Áp dụng cho các endpoint ``/api/v1`` đã có phiên bản thay thế ở ``/api/v2``:
- Đính kèm HTTP headers chuẩn:
  - ``Deprecation: true``
  - ``Sunset: <ngày RFC 7231>`` (mặc định ``Wed, 07 Apr 2027 00:00:00 GMT``)
  - ``Link: </api/v2/...>; rel="successor-version", </openapi/openapi-v2.yaml>; rel="alternate"``
  - ``Warning: 299 - "Deprecated API: ..."``
- Ghi warning log có cấu trúc qua ``student_assistant.audit`` (đã qua bộ lọc che secret)
  để đội vận hành đo lường lưu lượng còn gọi ``v1`` trong giai đoạn chuyển tiếp.
"""

from dataclasses import dataclass
import json
import logging
from datetime import datetime, timezone

from flask import Flask, current_app, g, request

from ..logging import AUDIT_LOGGER_NAME, sanitize_log_field
from .monitoring import record_deprecated_api_hit

DEFAULT_SUNSET_HTTP_DATE = "Wed, 07 Apr 2027 00:00:00 GMT"
V2_SPEC_URL = "/openapi/openapi-v2.yaml"


@dataclass(frozen=True)
class DeprecatedEndpointSpec:
    """Mô tả ánh xạ từ endpoint V1 bị ngưng hỗ trợ sang phiên bản V2 thay thế."""

    method: str
    rule: str
    successor_template: str
    reason: str


DEPRECATED_V1_ENDPOINTS: tuple[DeprecatedEndpointSpec, ...] = (
    DeprecatedEndpointSpec(
        method="GET",
        rule="/api/v1/documents",
        successor_template="/api/v2/documents",
        reason="Phiên bản v2 chuẩn hóa pagination envelope {items, pagination} và yêu cầu Bearer JWT.",
    ),
    DeprecatedEndpointSpec(
        method="GET",
        rule="/api/v1/chat/sessions",
        successor_template="/api/v2/chat/sessions",
        reason="Phiên bản v2 chuẩn hóa pagination envelope {items, pagination} và yêu cầu Bearer JWT.",
    ),
    DeprecatedEndpointSpec(
        method="GET",
        rule="/api/v1/chat/sessions/<session_id>/messages",
        successor_template="/api/v2/chat/sessions/{session_id}/messages",
        reason="Phiên bản v2 chuẩn hóa pagination envelope {items, pagination} và yêu cầu Bearer JWT.",
    ),
)

_DEPRECATED_BY_METHOD_RULE: dict[tuple[str, str], DeprecatedEndpointSpec] = {
    (spec.method.upper(), spec.rule): spec for spec in DEPRECATED_V1_ENDPOINTS
}


def find_deprecated_spec() -> DeprecatedEndpointSpec | None:
    """Tra cứu cấu hình deprecation cho request hiện tại theo Flask URL rule."""
    url_rule = request.url_rule
    if url_rule is None:
        return None
    return _DEPRECATED_BY_METHOD_RULE.get((request.method.upper(), url_rule.rule))


def resolve_successor_path(spec: DeprecatedEndpointSpec) -> str:
    """Thay thế các tham số động (ví dụ ``session_id``) vào đường dẫn V2 thay thế."""
    view_args = request.view_args or {}
    safe_args = {
        key: sanitize_log_field(value, max_length=128)
        for key, value in view_args.items()
    }
    try:
        return spec.successor_template.format(**safe_args)
    except KeyError:
        return spec.successor_template


def build_deprecation_headers(
    successor_path: str,
    sunset_date: str = DEFAULT_SUNSET_HTTP_DATE,
) -> dict[str, str]:
    """Tạo bộ HTTP headers chuẩn RFC 8594 / RFC 9745 cho endpoint deprecated."""
    return {
        "Deprecation": "true",
        "Sunset": sunset_date,
        "Link": (
            f'<{successor_path}>; rel="successor-version", '
            f'<{V2_SPEC_URL}>; rel="alternate"'
        ),
        "Warning": (
            f'299 - "Deprecated API: Endpoint này sẽ ngừng hỗ trợ sau {sunset_date}. '
            f'Vui lòng chuyển sang {successor_path}."'
        ),
    }


def register_api_deprecation(app: Flask) -> None:
    """Gắn middleware after_request bổ sung header Deprecation và ghi log cảnh báo."""

    @app.after_request
    def attach_deprecation_headers(response):
        spec = find_deprecated_spec()
        if spec is None:
            return response

        sunset_date = (
            current_app.config.get("API_DEPRECATION_SUNSET") or DEFAULT_SUNSET_HTTP_DATE
        )
        successor_path = resolve_successor_path(spec)
        for header_name, header_value in build_deprecation_headers(
            successor_path, sunset_date
        ).items():
            response.headers.setdefault(header_name, header_value)

        record_deprecated_api_hit(
            method=request.method.upper(),
            route=spec.rule,
            successor=spec.successor_template,
        )

        owner_id = getattr(g, "owner_id", None) or getattr(g, "client_session_id", None)
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": "api_deprecated_usage",
            "request_id": sanitize_log_field(getattr(g, "request_id", "-"), max_length=64),
            "method": sanitize_log_field(request.method, max_length=16),
            "path": sanitize_log_field(request.path, max_length=256),
            "successor": sanitize_log_field(successor_path, max_length=256),
            "sunset": sanitize_log_field(sunset_date, max_length=64),
            "status_code": response.status_code,
            "client_session_id": str(owner_id) if owner_id is not None else None,
            "reason": sanitize_log_field(spec.reason, max_length=256),
        }
        logging.getLogger(AUDIT_LOGGER_NAME).warning(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        )
        return response
