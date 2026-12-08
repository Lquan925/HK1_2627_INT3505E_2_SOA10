"""Chat sessions, persisted history and question submission."""

from flask import Blueprint, g, jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge

from ...extensions import db
from ...shared.auth import read_session_token
from . import schemas, service
from .errors import ChatError

bp = Blueprint("chat", __name__)


@bp.before_request
def authenticate():
    g.client_session_id = service.authenticate(read_session_token())


@bp.errorhandler(ChatError)
def handle_chat_error(error):
    db.session.rollback()
    return jsonify(error_code=error.code, message=str(error)), error.status


@bp.errorhandler(RequestEntityTooLarge)
def payload_too_large(_error):
    db.session.rollback()
    return jsonify(error_code="REQUEST_TOO_LARGE", message="Dữ liệu vượt giới hạn tải lên."), 413


@bp.post("/sessions")
def create_session():
    request.max_content_length = 16 * 1024
    values = schemas.create_session(request.get_json(silent=True) if request.is_json else None)
    return jsonify(service.create_session(g.client_session_id, values)), 201


@bp.get("/sessions")
def list_sessions():
    return jsonify(service.list_sessions(g.client_session_id, schemas.pagination(request.args, filters=True)))


@bp.get("/sessions/<session_id>/messages")
def list_messages(session_id):
    return jsonify(service.list_messages(
        g.client_session_id, schemas.session_id(session_id), schemas.pagination(request.args),
    ))


@bp.post("/sessions/<session_id>/messages")
def send_message(session_id):
    request.max_content_length = 32 * 1024
    if request.args:
        raise schemas.invalid("query")
    values = schemas.send_message(request.get_json(silent=True) if request.is_json else None)
    return jsonify(service.send_message(
        g.client_session_id, schemas.session_id(session_id), values,
    ))
