import pytest

from app.services import auth_core
from app.services.auth_core import (
    hash_password,
    issue_token,
    read_token,
    validate_password,
    verify_password,
)

SECRET = b"unit-test-secret"
PWD_HASH = "scrypt$16384$8$1$c2FsdA$ZGlnZXN0"


def test_hash_and_verify_password_roundtrip():
    stored = hash_password("matkhau-an-toan")
    assert stored.startswith("scrypt$")
    assert "matkhau-an-toan" not in stored
    assert verify_password("matkhau-an-toan", stored)
    assert not verify_password("sai-mat-khau", stored)


def test_hash_password_uses_random_salt():
    assert hash_password("trung-mat-khau") != hash_password("trung-mat-khau")


@pytest.mark.parametrize("stored", [None, "", "plain", "scrypt$x$y", "scrypt$1$8$1$!!$!!"])
def test_verify_password_rejects_malformed_hash(stored: str | None):
    assert not verify_password("bat-ky", stored)


@pytest.mark.parametrize(
    ("raw", "ok"),
    [("1234567", False), ("12345678", True), ("a" * 128, True), ("a" * 129, False)],
)
def test_validate_password_length(raw: str, ok: bool):
    assert (validate_password(raw) is None) is ok


def test_token_roundtrip_and_expiry():
    token = issue_token(42, PWD_HASH, now=1_000, ttl_seconds=60, secret=SECRET)
    claims = read_token(token, now=1_030, secret=SECRET)
    assert claims is not None and claims[0] == 42
    assert read_token(token, now=1_061, secret=SECRET) is None


@pytest.mark.parametrize(
    "mutate",
    [
        lambda t: t.replace("v2.42.", "v2.43."),  # đổi customer_id
        lambda t: t[:-2] + ("AA" if not t.endswith("AA") else "BB"),  # hỏng chữ ký
        lambda t: "v1" + t[2:],  # sai phiên bản (token cũ v1)
        lambda t: "",
        lambda t: "khong-phai-token",
    ],
)
def test_token_rejects_tampering(mutate):
    token = issue_token(42, PWD_HASH, now=1_000, ttl_seconds=60, secret=SECRET)
    assert read_token(mutate(token), now=1_010, secret=SECRET) is None


def test_token_rejects_other_secret():
    token = issue_token(42, PWD_HASH, now=1_000, ttl_seconds=60, secret=SECRET)
    assert read_token(token, now=1_010, secret=b"secret-khac") is None


def test_customer_id_from_authorization_header(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(auth_core, "_secret", lambda: SECRET)
    token = issue_token(7, PWD_HASH)
    tag = auth_core.password_tag(PWD_HASH)
    assert auth_core.token_from_header(f"Bearer {token}") == (7, tag)
    assert auth_core.token_from_header(f"bearer {token}") == (7, tag)
    assert auth_core.token_from_header(token) is None
    assert auth_core.token_from_header(None) is None
    assert auth_core.token_from_header("Bearer ") is None


async def _post(path: str, payload: dict, headers: dict | None = None):
    import httpx

    from app.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(path, json=payload, headers=headers or {})


async def test_register_rejects_invalid_phone_and_short_password():
    bad_phone = await _post(
        "/api/auth/register", {"name": "An", "phone": "12345", "password": "matkhau123"}
    )
    assert bad_phone.status_code == 422
    short_pw = await _post(
        "/api/auth/register", {"name": "An", "phone": "0912345678", "password": "123"}
    )
    assert short_pw.status_code == 422
    assert "8 ký tự" in short_pw.json()["detail"]


async def test_me_requires_valid_token():
    import httpx

    from app.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        for headers in ({}, {"Authorization": "Bearer v2.1.1.x.sai"}):
            resp = await client.get("/api/auth/me", headers=headers)
            assert resp.status_code == 401


async def test_auth_endpoints_are_rate_limited(monkeypatch: pytest.MonkeyPatch):
    from app.config import settings

    monkeypatch.setattr(settings, "auth_rate_per_ip", 2)
    payload = {"name": "An", "phone": "123", "password": "matkhau123"}
    codes = [(await _post("/api/auth/register", payload)).status_code for _ in range(3)]
    assert codes == [422, 422, 429]
