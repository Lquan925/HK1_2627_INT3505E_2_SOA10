"""Blueprint phiên Extension và consent dữ liệu Portal (UC02)."""

from flask import Blueprint, g, jsonify

from . import schemas, service
from ...errors import service_unavailable
from ...shared.auth import (
    current_owner_id,
    issue_access_token,
    issue_access_token_details,
    require_session,
)
from ...shared.validation import json_object

sessions_bp = Blueprint("client_sessions", __name__)
consents_bp = Blueprint("consents", __name__)


@sessions_bp.post("")
def create_client_session():
    """Cấp phiên ẩn danh mới; không cần token (security: [] trong đặc tả).

    Trả kèm ``access_token`` (JWT Bearer) khi đã cấu hình ``JWT_SECRET``; token
    opaque ``session_token`` giữ nguyên cho client cũ.
    """
    session, token = service.create_client_session()
    g.owner_id = session.id
    return jsonify(schemas.serialize_session(session, token, issue_access_token(session))), 201


@sessions_bp.post("/current/token")
@require_session
def refresh_client_session_token():
    """Cấp lại JWT Bearer ngắn hạn cho phiên hiện tại còn hiệu lực trong DB."""
    issued = issue_access_token_details(g.client_session)
    if issued is None:
        raise service_unavailable(
            "Chưa cấu hình JWT secret hợp lệ để cấp Bearer token.",
            {"error": "JWT_NOT_CONFIGURED"},
        )
    access_token, expires_at = issued
    return jsonify(schemas.serialize_access_token(g.client_session, access_token, expires_at)), 200


@sessions_bp.delete("/current")
@require_session
def revoke_client_session():
    """Thu hồi phiên hiện tại; token cũ bị chặn ở lần gọi sau."""
    service.revoke_session(g.client_session)
    return "", 204


@consents_bp.get("")
@require_session
def list_consents():
    """Danh sách consent của owner; chưa có bản ghi nghĩa là chưa cấp quyền."""
    consents = service.list_consents(current_owner_id())
    return jsonify(
        [schemas.serialize_consent(consent, course_ids) for consent, course_ids in consents]
    ), 200


@consents_bp.put("")
@require_session
def update_consent():
    """Cấp, thay đổi phạm vi hoặc thu hồi consent cho một cặp category + purpose."""
    payload = schemas.parse_update_consent(json_object(max_bytes=64 * 1024))
    consent, course_ids = service.update_consent(current_owner_id(), payload)
    return jsonify(schemas.serialize_consent(consent, course_ids)), 200

