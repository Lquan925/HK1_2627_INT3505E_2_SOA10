"""Blueprint phiên Extension và consent dữ liệu Portal (UC02)."""

from flask import Blueprint, g, jsonify

from . import schemas, service
from ...shared.auth import current_owner_id, issue_access_token, require_session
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
    return jsonify(schemas.serialize_session(session, token, issue_access_token(session))), 201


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
    payload = schemas.parse_update_consent(json_object())
    consent, course_ids = service.update_consent(current_owner_id(), payload)
    return jsonify(schemas.serialize_consent(consent, course_ids)), 200

