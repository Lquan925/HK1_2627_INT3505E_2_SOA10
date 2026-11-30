"""HTTP entry points for document sync, retrieval and summarization."""

from flask import Blueprint, g, jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge

from ...errors import ApiError
from ...extensions import db
from . import repository, schemas, service, summary
from .dependencies import require_dependency
from .errors import DocumentError
from .extraction import extract_upload

bp = Blueprint("documents", __name__)


@bp.before_request
def authenticate():
    token = request.headers.get("X-Session-Token")
    owner = require_dependency("DOCUMENT_AUTH").authenticate(token) if token else None
    if owner is None:
        raise service.invalid_session()
    g.client_session_id = owner


@bp.errorhandler(DocumentError)
def handle_document_error(error):
    db.session.rollback()
    return jsonify(error_code=error.code, message=str(error)), error.status


@bp.errorhandler(ApiError)
def handle_shared_error(error):
    db.session.rollback()
    return error.to_response()


@bp.errorhandler(RequestEntityTooLarge)
def payload_too_large(_error):
    db.session.rollback()
    return jsonify(error_code="DOCUMENT_TOO_LARGE", message="Dữ liệu vượt giới hạn tải lên."), 413


@bp.post("/sync")
def sync():
    owner = g.client_session_id
    if request.mimetype == "multipart/form-data":
        request.max_content_length = schemas.MAX_FILE_BYTES + 64 * 1024
        request.max_form_parts = 16
        metadata = schemas.sync_metadata(request.form)
        files = request.files.getlist("file")
        if len(files) != 1:
            raise schemas.invalid("file")
        service.authorize_sync(owner, metadata)
        sections, partial = extract_upload(files[0])
    elif request.is_json:
        request.max_content_length = 4 * 1024 * 1024
        data = schemas.object_value(request.get_json(silent=True))
        metadata = schemas.sync_metadata(data)
        service.authorize_sync(owner, metadata)
        sections, partial = schemas.sync_sections(data)
    else:
        raise schemas.invalid("Content-Type")
    result, status = service.sync_document(owner, metadata, sections, partial)
    return jsonify(result), status


@bp.get("")
def get_documents():
    course_id = schemas.optional_text(request.args, "course_id")
    limit = schemas.integer_arg(request.args, "limit", 50, 1, 100)
    offset = schemas.integer_arg(request.args, "offset", 0, 0, 2_147_483_647)
    documents = repository.list_documents(g.client_session_id, course_id, limit, offset)
    return jsonify([schemas.metadata_response(doc) for doc in documents])


@bp.get("/search")
def search():
    args = request.args
    query = schemas.text_value(args.get("query"), "query", 1000)
    ids = schemas.document_scope(args.get("document_id"), args.getlist("document_ids") or None)
    course_id = schemas.optional_text(args, "course_id")
    limit = schemas.integer_arg(args, "limit", 5, 1, 20)
    return jsonify(service.search_documents(g.client_session_id, ids, course_id, query, limit))


@bp.get("/<document_id>/chunks/<chunk_id>")
def chunk_detail(document_id, chunk_id):
    return jsonify(service.get_chunk(
        g.client_session_id, schemas.uuid_value(document_id, "document_id"),
        schemas.uuid_value(chunk_id, "chunk_id"),
    ))


@bp.post("/summarize")
def summarize():
    request.max_content_length = 32 * 1024
    data = schemas.object_value(request.get_json(silent=True))
    if "document_id" in data and "document_ids" in data:
        raise schemas.invalid("document_id/document_ids")
    ids = schemas.document_scope(data.get("document_id"), data.get("document_ids"))
    detail_level = data.get("detail_level", "SHORT")
    if detail_level not in ("SHORT", "DETAILED"):
        raise schemas.invalid("detail_level")
    topic = schemas.optional_text(data, "topic", 1000)
    if "document_ids" in data and topic is None:
        raise schemas.invalid("topic")
    course_id = schemas.optional_text(data, "course_id")
    session_id = data.get("session_id")
    if session_id is not None:
        session_id = schemas.uuid_value(session_id, "session_id")
    return jsonify(summary.summarize_documents(g.client_session_id, ids, course_id, topic, detail_level, session_id))
