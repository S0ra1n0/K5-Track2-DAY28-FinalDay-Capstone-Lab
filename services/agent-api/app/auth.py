"""JWT HS256 (CONTRACTS mục 2) và ma trận quyền (API-SPEC). Tự cài lại, khớp libs/authz của Gateway."""
import hmac
import time

import jwt
from fastapi import Header, HTTPException

from . import config

ROLES = {"viewer", "analyst", "admin", "research"}

# công cụ -> vai trò được dùng (API-SPEC "Ma trận quyền công cụ")
PERMS: dict[str, set[str]] = {
    "describe_dataset": {"viewer", "analyst", "admin", "research"},
    "read_crm": {"viewer", "analyst", "admin"},
    "read_erp": {"analyst", "admin"},
    "query_gold": {"viewer", "analyst", "admin"},
    "get_lineage": {"viewer", "analyst", "admin"},
    "search_documents": {"viewer", "analyst", "admin", "research"},
    "get_document": {"viewer", "analyst", "admin", "research"},
    "create_credit_request": {"analyst", "admin"},
    "run_python": {"viewer", "analyst", "admin"},
    "ask_research_agent": {"analyst", "admin"},
}


class User:
    def __init__(self, sub: str, role: str, token: str):
        self.sub, self.role, self.token = sub, role, token


def issue(sub: str, role: str, ttl: int = config.JWT_TTL) -> str:
    now = int(time.time())
    return jwt.encode({"iss": config.JWT_ISS, "sub": sub, "role": role, "iat": now, "exp": now + ttl},
                      config.JWT_SECRET, algorithm="HS256")


def verify(token: str) -> User:
    try:
        c = jwt.decode(token, config.JWT_SECRET, algorithms=["HS256"], issuer=config.JWT_ISS,
                       options={"require": ["exp", "sub", "role", "iat"]})
    except jwt.PyJWTError:
        raise HTTPException(401, "token không hợp lệ hoặc hết hạn")
    if c["role"] not in ROLES or not isinstance(c["sub"], str) or not c["sub"]:
        raise HTTPException(401, "token không hợp lệ")
    return User(c["sub"], c["role"], token)


def current_user(authorization: str = Header(default="")) -> User:
    scheme, _, tok = authorization.partition(" ")
    if scheme.lower() != "bearer" or not tok:
        raise HTTPException(401, "thiếu Bearer token")
    return verify(tok)


def check_login(username: str, password: str) -> str | None:
    """Trả role nếu đúng, None nếu sai (so sánh hằng thời gian)."""
    expected = config.USERS.get(username)
    ok = bool(expected) and hmac.compare_digest(password.encode(), expected.encode())
    return username if ok else None  # tên người dùng trùng tên vai trò (analyst/viewer)


def allowed(tool: str, role: str) -> bool:
    return role in PERMS.get(tool, set())
