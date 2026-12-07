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


@pytest.mark.parametrize("token", ["", "not-a-jwt", "a.b", "a.b.c.d", "x" * 5000])
def test_malformed_tokens_are_rejected(token):
    with pytest.raises(jwt.JwtError):
        jwt.decode(token, SECRET)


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
    with request_app.test_request_context():
        assert read_session_token() is None


def test_conflicting_headers_are_rejected(request_app):
    with request_app.test_request_context(
        headers={"Authorization": "Bearer jwt-value", "X-Session-Token": "other-value"}
    ):
        with pytest.raises(ApiError) as error:
            read_session_token()
    assert error.value.status_code == 400
    assert error.value.details == {"error": "AMBIGUOUS_SESSION_TOKEN"}
