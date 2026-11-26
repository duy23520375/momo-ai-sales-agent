"""Xác thực khách hàng: băm mật khẩu (scrypt) và token đăng nhập ký HMAC — chỉ dùng stdlib."""

import base64
import binascii
import hashlib
import hmac
import logging
import secrets
import time
from functools import lru_cache

from app.config import settings

logger = logging.getLogger(__name__)

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
TOKEN_TTL_SECONDS = 30 * 24 * 3600
_TOKEN_VERSION = "v1"
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def validate_password(password: str) -> str | None:
    """Trả về thông báo lỗi tiếng Việt nếu mật khẩu không hợp lệ, ngược lại None."""
    if len(password) < PASSWORD_MIN_LENGTH:
        return f"Mật khẩu cần tối thiểu {PASSWORD_MIN_LENGTH} ký tự."
    if len(password) > PASSWORD_MAX_LENGTH:
        return f"Mật khẩu tối đa {PASSWORD_MAX_LENGTH} ký tự."
    return None


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=_SCRYPT_DKLEN,
        maxmem=128 * r * (n + p + 2),
    )


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, _SCRYPT_N, _SCRYPT_R, _SCRYPT_P)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${_b64e(salt)}${_b64e(digest)}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        algo, n, r, p, salt_b64, digest_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        expected = _b64d(digest_b64)
        actual = _scrypt(password, _b64d(salt_b64), int(n), int(r), int(p))
    except (ValueError, TypeError, binascii.Error):
        return False
    return hmac.compare_digest(actual, expected)


@lru_cache
def _secret() -> bytes:
    configured = settings.auth_secret.get_secret_value().strip()
    if configured:
        return configured.encode("utf-8")
    # Không cấu hình AUTH_SECRET: dùng khóa ngẫu nhiên theo tiến trình (token mất hiệu lực khi
    # khởi động lại). Chấp nhận cho môi trường dev, bắt buộc đặt AUTH_SECRET khi deploy.
    logger.warning("AUTH_SECRET is not set; using an ephemeral signing key for login tokens.")
    return secrets.token_bytes(32)


def _sign(payload: str, secret: bytes) -> str:
    return _b64e(hmac.new(secret, payload.encode("ascii"), hashlib.sha256).digest())


def issue_token(
    customer_id: int,
    *,
    now: float | None = None,
    ttl_seconds: int = TOKEN_TTL_SECONDS,
    secret: bytes | None = None,
) -> str:
    expires = int((now if now is not None else time.time()) + ttl_seconds)
    payload = f"{_TOKEN_VERSION}.{int(customer_id)}.{expires}"
    return f"{payload}.{_sign(payload, secret or _secret())}"


def read_token(
    token: str,
    *,
    now: float | None = None,
    secret: bytes | None = None,
) -> int | None:
    """Trả customer_id nếu token hợp lệ và còn hạn, ngược lại None."""
    parts = token.strip().split(".")
    if len(parts) != 4 or parts[0] != _TOKEN_VERSION:
        return None
    payload = ".".join(parts[:3])
    if not hmac.compare_digest(parts[3], _sign(payload, secret or _secret())):
        return None
    try:
        customer_id = int(parts[1])
        expires = int(parts[2])
    except ValueError:
        return None
    if customer_id <= 0 or expires < (now if now is not None else time.time()):
        return None
    return customer_id


def customer_id_from_header(authorization: str | None) -> int | None:
    """Đọc header `Authorization: Bearer <token>`; sai định dạng/hết hạn → None."""
    if not authorization:
        return None
    scheme, _, token = authorization.strip().partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return read_token(token)
