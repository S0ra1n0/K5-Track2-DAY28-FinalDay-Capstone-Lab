import base64
import json
import time

import jwt
import pytest

from authz import (AuthError, Forbidden, TOOL_ROLES, allowed_min_roles, authorize, bearer,
                   issue, verify)

S = "x" * 40


def _b64(d):
    return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()


def test_roundtrip():
    c = verify(issue("u1", "analyst", 60, S), S)
    assert c["sub"] == "u1" and c["role"] == "analyst" and c["iss"] == "vin-day28"


def test_alg_none_rejected():
    t = f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{_b64({'iss': 'vin-day28', 'sub': 'a', 'role': 'admin', 'exp': int(time.time()) + 99})}."
    with pytest.raises(AuthError):
        verify(t, S)


def test_expired_wrong_iss_wrong_key_missing_claims():
    now = int(time.time())
    with pytest.raises(AuthError):
        verify(jwt.encode({"iss": "vin-day28", "sub": "a", "role": "viewer", "exp": now - 5}, S, "HS256"), S)
    with pytest.raises(AuthError):
        verify(jwt.encode({"iss": "evil", "sub": "a", "role": "viewer", "exp": now + 50}, S, "HS256"), S)
    with pytest.raises(AuthError):
        verify(issue("a", "viewer", 60, "y" * 40), S)
    with pytest.raises(AuthError):  # thiếu exp
        verify(jwt.encode({"iss": "vin-day28", "sub": "a", "role": "viewer"}, S, "HS256"), S)
    with pytest.raises(AuthError):  # thiếu sub
        verify(jwt.encode({"iss": "vin-day28", "role": "viewer", "exp": now + 50}, S, "HS256"), S)


def test_other_alg_rejected():
    t = jwt.encode({"iss": "vin-day28", "sub": "a", "role": "viewer", "exp": int(time.time()) + 50}, S, "HS384")
    with pytest.raises(AuthError):
        verify(t, S)


def test_unknown_role_forbidden():
    t = jwt.encode({"iss": "vin-day28", "sub": "a", "role": "root", "exp": int(time.time()) + 50}, S, "HS256")
    with pytest.raises(Forbidden):
        verify(t, S)


def test_matrix():
    v = issue("v", "viewer", 60, S)
    a = issue("a", "analyst", 60, S)
    r = issue("r", "research", 60, S)
    with pytest.raises(Forbidden):
        authorize(v, "read_erp", S)
    with pytest.raises(Forbidden):
        authorize(v, "create_credit_request", S)
    with pytest.raises(Forbidden):
        authorize(r, "read_crm", S)
    assert authorize(a, "read_erp", S)["role"] == "analyst"
    assert authorize(r, "search_documents", S)["role"] == "research"
    assert set(TOOL_ROLES["create_credit_request"]) == {"analyst", "admin"}


def test_allowed_min_roles():
    assert allowed_min_roles("viewer") == ["viewer"]
    assert allowed_min_roles("analyst") == ["viewer", "analyst"]
    assert allowed_min_roles("research") == ["viewer", "analyst", "admin"]
    with pytest.raises(Forbidden):
        allowed_min_roles("x")


def test_bearer():
    assert bearer("Bearer abc") == "abc"
    for bad in (None, "", "abc", "Basic abc"):
        with pytest.raises(AuthError):
            bearer(bad)
