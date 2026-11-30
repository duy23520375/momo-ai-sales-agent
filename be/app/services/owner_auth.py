"""Xác thực Chủ shop cho bàn điều hành /admin và API quản trị /api/admin/*."""

import hmac
import time
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request

from app.config import settings
from app.services import auth_core
from app.services.demo_protection import client_ip, enforce_rate

OWNER_TOKEN_TTL_SECONDS = 7 * 24 * 3600
_OWNER_TOKEN_VERSION = "v2_owner"


@dataclass(frozen=True)
class OwnerIdentity:
    username: str
    name: str
    auth_mode: str  # "password" | "demo"


def _owner_password_tag(secret: bytes) -> str:
    password = settings.owner_password.get_secret_value().strip()
    return auth_core.password_tag(f"owner:{password}", secret=secret)


def verify_owner_credentials(username: str, password: str) -> bool:
    """So khớp hằng thời gian thông tin đăng nhập Chủ shop từ cấu hình."""
    clean_user = username.strip()
    expected_user = settings.owner_username.strip()
    expected_password = settings.owner_password.get_secret_value().strip()
    if not clean_user or not expected_user or not password or not expected_password:
        return False
    user_ok = hmac.compare_digest(clean_user.encode("utf-8"), expected_user.encode("utf-8"))
    pwd_ok = hmac.compare_digest(
        password.encode("utf-8"), expected_password.encode("utf-8")
    )
    return user_ok and pwd_ok


def issue_owner_token(
    *,
    auth_mode: str = "password",
    now: float | None = None,
    ttl_seconds: int = OWNER_TOKEN_TTL_SECONDS,
    secret: bytes | None = None,
) -> str:
    key = secret or auth_core._secret()
    expires = int((now if now is not None else time.time()) + ttl_seconds)
    mode = "demo" if auth_mode == "demo" else "password"
    payload = f"{_OWNER_TOKEN_VERSION}.{mode}.{expires}.{_owner_password_tag(key)}"
    return f"{payload}.{auth_core._sign(payload, key)}"


def read_owner_token(
    token: str,
    *,
    now: float | None = None,
    secret: bytes | None = None,
) -> tuple[str, str] | None:
    """Giải mã token Chủ shop; trả (auth_mode, pwd_tag) nếu chữ ký & hạn hợp lệ."""
    cleaned = token.strip()
    if not cleaned or not cleaned.isascii():
        return None
    parts = cleaned.split(".")
    if len(parts) != 5 or parts[0] != _OWNER_TOKEN_VERSION:
        return None
    mode, raw_exp, tag, sig = parts[1], parts[2], parts[3], parts[4]
    if mode not in {"password", "demo"}:
        return None
    key = secret or auth_core._secret()
    payload = ".".join(parts[:4])
    if not hmac.compare_digest(sig, auth_core._sign(payload, key)):
        return None
    try:
        expires = int(raw_exp)
    except ValueError:
        return None
    if expires < (now if now is not None else time.time()):
        return None
    return mode, tag


def verify_owner_authorization(authorization: str | None) -> OwnerIdentity:
    """Xác thực header Authorization cho route Chủ shop; từ chối 403 với token khách hàng."""
    if not authorization:
        raise HTTPException(
            status_code=401,
            detail="Vui lòng đăng nhập tài khoản Chủ shop để truy cập bàn điều hành.",
        )
    scheme, _, token = authorization.strip().partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(
            status_code=401,
            detail="Phiên quản trị không hợp lệ. Vui lòng đăng nhập lại.",
        )

    # Phân biệt rõ token khách hàng (`v2.<id>...`) để trả 403 thay vì lẫn quyền.
    if auth_core.read_token(token) is not None:
        raise HTTPException(
            status_code=403,
            detail="Tài khoản khách hàng không có quyền truy cập bàn điều hành Chủ shop.",
        )

    parsed = read_owner_token(token)
    if parsed is None:
        raise HTTPException(
            status_code=401,
            detail="Phiên đăng nhập Chủ shop đã hết hạn hoặc không hợp lệ.",
        )
    mode, tag = parsed
    mode_enabled = (
        settings.owner_demo_login_effective
        if mode == "demo"
        else settings.is_owner_password_configured
    )
    if not mode_enabled:
        raise HTTPException(
            status_code=401,
            detail="Chế độ đăng nhập này của Chủ shop đang tắt. Vui lòng đăng nhập lại.",
        )
    expected_tag = _owner_password_tag(auth_core._secret())
    if not hmac.compare_digest(tag, expected_tag):
        raise HTTPException(
            status_code=401,
            detail="Mật khẩu Chủ shop đã thay đổi, vui lòng đăng nhập lại.",
        )
    return OwnerIdentity(
        username=settings.owner_username,
        name=settings.owner_name,
        auth_mode=mode,
    )


def limit_owner_auth_attempts(request: Request) -> None:
    """Giới hạn số lần thử đăng nhập Chủ shop theo IP."""
    enforce_rate(
        request.app.state.demo_rate_limiter,
        ("owner_auth", "ip", client_ip(request.scope)),
        settings.auth_rate_per_ip,
    )


async def require_owner(
    authorization: Annotated[str | None, Header()] = None,
) -> OwnerIdentity:
    return verify_owner_authorization(authorization)


CurrentOwner = Annotated[OwnerIdentity, Depends(require_owner)]
