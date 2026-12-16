"""JWT HS256 và ma trận quyền công cụ (một nguồn duy nhất, khớp docs/API-SPEC.md).

- Thuật toán cố định HS256: token `alg=none` hoặc HS384... đều bị từ chối.
- Bắt buộc claims `exp`, `sub`, `role`, `iss == "vin-day28"`.
- Vai trò lạ -> Forbidden. Mọi lỗi xác thực dùng AuthError (không lộ chi tiết khóa).
"""
from __future__ import annotations

import os
import time

import jwt

ISSUER = "vin-day28"
ALGORITHM = "HS256"
ROLES = ("viewer", "analyst", "admin", "research")
# Thứ tự cho min_role của tài liệu: viewer < analyst < admin
DOC_LEVELS = ("viewer", "analyst", "admin")

_ALL = ("viewer", "analyst", "admin", "research")
_READ = ("viewer", "analyst", "admin")
_ANALYST = ("analyst", "admin")

TOOL_ROLES: dict[str, tuple[str, ...]] = {
    "describe_dataset": _ALL,
    "read_crm": _READ,
    "read_erp": _ANALYST,
    "query_gold": _READ,
    "get_lineage": _READ,
    "search_documents": _ALL,
    "get_document": _ALL,
    "create_credit_request": _ANALYST,
    "run_python": _READ,
    "ask_research_agent": _ANALYST,
}


class AuthError(Exception):
    """Token thiếu, sai chữ ký, hết hạn, sai issuer hoặc thiếu claim bắt buộc (HTTP 401)."""


class Forbidden(Exception):
    """Token hợp lệ nhưng vai trò không được phép (HTTP 403)."""


def _secret(secret: str | None) -> str:
    s = secret or os.environ.get("JWT_SECRET", "")
    if not s:
        raise AuthError("server chưa cấu hình JWT_SECRET")
    return s


def issue(sub: str, role: str, ttl: int = 3600, secret: str | None = None) -> str:
    if role not in ROLES:
        raise Forbidden(f"vai trò không hợp lệ: {role}")
    now = int(time.time())
    claims = {"iss": ISSUER, "sub": sub, "role": role, "iat": now, "exp": now + int(ttl)}
    return jwt.encode(claims, _secret(secret), algorithm=ALGORITHM)


def verify(token: str, secret: str | None = None) -> dict:
    """Trả claims đã kiểm. AuthError nếu token hỏng; Forbidden nếu vai trò lạ."""
    if not token or not isinstance(token, str):
        raise AuthError("thiếu token")
    try:
        claims = jwt.decode(
            token,
            _secret(secret),
            algorithms=[ALGORITHM],  # cố định: không bao giờ đọc alg từ header
            issuer=ISSUER,
            options={"require": ["exp", "sub", "role", "iss"]},
        )
    except jwt.PyJWTError as e:
        raise AuthError(f"token không hợp lệ: {type(e).__name__}") from None
    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise AuthError("token không hợp lệ: sub")
    if claims.get("role") not in ROLES:
        raise Forbidden(f"vai trò không hợp lệ: {claims.get('role')!r}")
    return claims


def bearer(header_value: str | None) -> str:
    """Tách token từ giá trị header Authorization ('Bearer <jwt>')."""
    if not header_value:
        raise AuthError("thiếu header Authorization")
    parts = header_value.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise AuthError("Authorization phải dạng 'Bearer <token>'")
    return parts[1].strip()


def authorize(token: str, tool: str, secret: str | None = None) -> dict:
    """verify + kiểm ma trận. Trả claims; Forbidden nếu vai trò không được dùng `tool`."""
    claims = verify(token, secret)
    allowed = TOOL_ROLES.get(tool)
    if allowed is None:
        raise Forbidden(f"công cụ lạ: {tool}")
    if claims["role"] not in allowed:
        raise Forbidden(f"vai trò {claims['role']} không được dùng {tool}")
    return claims


def allowed_min_roles(role: str) -> list[str]:
    """Các min_role của tài liệu mà `role` được đọc (dùng làm filter.must trong Qdrant)."""
    if role == "viewer":
        return ["viewer"]
    if role == "analyst":
        return ["viewer", "analyst"]
    if role in ("admin", "research"):
        return list(DOC_LEVELS)
    raise Forbidden(f"vai trò không hợp lệ: {role!r}")
