"""Kiểm tra JWT HS256 và cách đọc token từ header, không cần database."""

import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from flask import Flask

from student_assistant.errors import ApiError
from student_assistant.extensions import db
from student_assistant.shared import jwt
from student_assistant.shared.auth import read_session_token

SECRET = "unit-test-jwt-secret-0123456789abcdef"


def future(seconds=600):
    return datetime.now(timezone.utc) + timedelta(seconds=seconds)


def test_round_trip_returns_session_id():
    session_id = uuid4()
    token = jwt.encode(session_id, future(), SECRET)
    claims = jwt.decode(token, SECRET)
    assert claims["session_id"] == session_id
    assert claims["expires_at"] > int(datetime.now(timezone.utc).timestamp())


def test_token_has_three_parts_and_hs256_header():
    token = jwt.encode(uuid4(), future(), SECRET)
    assert token.count(".") == 2
    header = json.loads(jwt._b64decode(token.split(".")[0]))
    assert header == {"alg": "HS256", "typ": "JWT"}


def test_wrong_secret_is_rejected():
    token = jwt.encode(uuid4(), future(), SECRET)
    with pytest.raises(jwt.JwtError):
        jwt.decode(token, "another-secret-0123456789abcdefghij")


def test_tampered_payload_is_rejected():
    token = jwt.encode(uuid4(), future(), SECRET)
    header, _, signature = token.split(".")
    forged_payload = jwt._b64encode(json.dumps({"sub": str(uuid4()), "iss": jwt.ISSUER,
                                                "exp": 9999999999}, separators=(",", ":")).encode())
    with pytest.raises(jwt.JwtError):
        jwt.decode(f"{header}.{forged_payload}.{signature}", SECRET)


def test_algorithm_none_is_rejected():
    payload = jwt._b64encode(json.dumps({"sub": str(uuid4()), "iss": jwt.ISSUER,
                                         "exp": 9999999999}, separators=(",", ":")).encode())
    header = jwt._b64encode(json.dumps({"alg": "none", "typ": "JWT"}, separators=(",", ":")).encode())
    with pytest.raises(jwt.JwtError):
        jwt.decode(f"{header}.{payload}.", SECRET)


def test_foreign_issuer_is_rejected():
    session_id = uuid4()
    header = jwt._b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = jwt._b64encode(json.dumps({"sub": str(session_id), "iss": "someone-else",
                                         "exp": 9999999999}, separators=(",", ":")).encode())
    signature = jwt._sign(jwt._signing_input(header, payload), SECRET)
    with pytest.raises(jwt.JwtError):
        jwt.decode(f"{header}.{payload}.{signature}", SECRET)


def test_expired_token_is_rejected():
    session_id = uuid4()
    token = jwt.encode(session_id, datetime.now(timezone.utc) - timedelta(seconds=1), SECRET,
                       issued_at=datetime.now(timezone.utc) - timedelta(hours=1))
    with pytest.raises(jwt.JwtError):
        jwt.decode(token, SECRET)


def test_short_secret_cannot_encode_or_decode():
    assert jwt.secret_is_usable(SECRET) is True
    assert jwt.secret_is_usable("too-short") is False
    assert jwt.secret_is_usable(None) is False
    with pytest.raises(jwt.JwtError):
        jwt.encode(uuid4(), future(), "too-short")
    with pytest.raises(jwt.JwtError):
        jwt.decode("a.b.c", "too-short")


@pytest.mark.parametrize("token", ["", "not-a-jwt", "a.b", "a.b.c.d", "x" * 5000, "ü.b.c", "a.việt.c"])
def test_malformed_tokens_are_rejected(token):
    with pytest.raises(jwt.JwtError):
        jwt.decode(token, SECRET)


@pytest.mark.parametrize(
    "claims",
    [
        {"sub": str(uuid4()), "iss": jwt.ISSUER, "exp": True},
        {"sub": 12345, "iss": jwt.ISSUER, "exp": 9999999999},
        {"sub": str(uuid4()), "iss": jwt.ISSUER, "exp": "9999999999"},
        {"sub": str(uuid4()), "iss": jwt.ISSUER, "iat": True, "exp": 9999999999},
    ],
)
def test_strict_claim_types_are_enforced(claims):
    header = jwt._b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = jwt._b64encode(json.dumps(claims, separators=(",", ":")).encode())
    signature = jwt._sign(jwt._signing_input(header, payload), SECRET)
    with pytest.raises(jwt.JwtError):
        jwt.decode(f"{header}.{payload}.{signature}", SECRET)


@pytest.fixture
def request_app():
    """App tối giản chỉ để dựng request context cho read_session_token."""
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI="sqlite://", JWT_SECRET=SECRET)
    db.init_app(app)
    with app.app_context():
        yield app


def test_bearer_header_wins_and_opaque_header_still_works(request_app):
    with request_app.test_request_context(headers={"Authorization": f"Bearer {SECRET}"}):
        assert read_session_token() == SECRET
    with request_app.test_request_context(headers={"X-Session-Token": "opaque-token"}):
        assert read_session_token() == "opaque-token"
    with request_app.test_request_context(headers={"Authorization": "Bearer same", "X-Session-Token": "same"}):
        assert read_session_token() == "same"
    with request_app.test_request_context(headers={"Authorization": "Basic abcdef"}):
        assert read_session_token() is None
    with request_app.test_request_context():
        assert read_session_token() is None


@pytest.mark.parametrize(
    "headers",
    [
        {"Authorization": "Bearer jwt-value", "X-Session-Token": "other-value"},
        {"Authorization": "Basic abcdef", "X-Session-Token": "opaque-value"},
        {"Authorization": "Bearer   ", "X-Session-Token": "opaque-value"},
    ],
)
def test_conflicting_headers_are_rejected(request_app, headers):
    with request_app.test_request_context(headers=headers):
        with pytest.raises(ApiError) as error:
            read_session_token()
    assert error.value.status_code == 400
    assert error.value.details == {"error": "AMBIGUOUS_SESSION_TOKEN"}


def test_refresh_endpoint_and_non_ascii_bearer_handling(tmp_path):
    import sqlalchemy as sa
    from student_assistant import create_app
    from student_assistant.modules.auth.models import ClientSession, ConsentCourse, DataConsent

    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": sa.URL.create("sqlite", database=str(tmp_path / "jwt.sqlite")),
            "JWT_SECRET": SECRET,
            "JWT_TTL_SECONDS": 600,
        }
    )
    with app.app_context():
        @sa.event.listens_for(db.engine, "connect")
        def sqlite_functions(conn, _record):
            conn.create_function("btrim", 1, lambda value: value.strip() if value is not None else None)

        db.metadata.create_all(
            db.engine,
            tables=[ClientSession.__table__, DataConsent.__table__, ConsentCourse.__table__],
        )
    try:
        client = app.test_client()

        created = client.post("/api/v1/client-sessions")
        assert created.status_code == 201
        body = created.get_json()
        assert body["token_type"] == "Bearer"
        assert body["access_token"].count(".") == 2

        # Non-ASCII malformed Bearer token must return 401, never 500.
        bad_unicode = client.get("/api/v1/consents", headers={"Authorization": "Bearer ü.b.c"})
        assert bad_unicode.status_code == 401

        # Refresh via X-Session-Token issues a valid Bearer JWT for the same session.
        refreshed = client.post(
            "/api/v1/client-sessions/current/token",
            headers={"X-Session-Token": body["session_token"]},
        )
        assert refreshed.status_code == 200
        refreshed_body = refreshed.get_json()
        assert refreshed_body["client_session_id"] == body["client_session_id"]
        assert refreshed_body["token_type"] == "Bearer"
        assert client.get(
            "/api/v1/consents",
            headers={"Authorization": f"Bearer {refreshed_body['access_token']}"},
        ).status_code == 200

        # Without JWT_SECRET configured, refresh returns 503 JWT_NOT_CONFIGURED.
        app.config["JWT_SECRET"] = None
        no_secret = client.post(
            "/api/v1/client-sessions/current/token",
            headers={"X-Session-Token": body["session_token"]},
        )
        assert no_secret.status_code == 503
        assert no_secret.get_json()["details"] == {"error": "JWT_NOT_CONFIGURED"}
        app.config["JWT_SECRET"] = SECRET

        # Revoking the session immediately blocks token refresh too.
        assert client.delete(
            "/api/v1/client-sessions/current",
            headers={"Authorization": f"Bearer {refreshed_body['access_token']}"},
        ).status_code == 204
        assert client.post(
            "/api/v1/client-sessions/current/token",
            headers={"X-Session-Token": body["session_token"]},
        ).status_code == 401
    finally:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()
