import asyncio
from functools import partial

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from app.config import settings
from app.main import app
from app.services.upload_store import MAX_UPLOAD_BYTES

CHAT = "/api/chat/stream"
UPLOAD = "/api/uploads"
IMAGE_MISSING = {"message": "Xin chào", "image_ref": "img_missing"}


def client_for(address: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=(address, 50000)),
        base_url="http://test",
    )


@pytest.fixture
def limits(monkeypatch):
    return partial(monkeypatch.setitem, settings.__dict__)


async def test_chat_ip_limit_blocks_session_rotation_and_forged_forwarded_for(limits):
    limits("chat_rate_per_ip", 2)
    async with client_for("192.0.2.1") as client:
        results = await asyncio.gather(
            *(
                client.post(
                    CHAT,
                    json={**IMAGE_MISSING, "session_id": f"demo-ip-{index}"},
                    headers={"X-Forwarded-For": f"203.0.113.{index + 1}"},
                )
                for index in range(4)
            )
        )
    assert sorted(response.status_code for response in results) == [404, 404, 429, 429]
    assert all(
        int(response.headers["retry-after"]) > 0
        for response in results
        if response.is_error and response.status_code == 429
    )
    async with client_for("192.0.2.2") as other:
        assert (
            await other.post(CHAT, json={**IMAGE_MISSING, "session_id": "demo-ip-other"})
        ).status_code == 404


async def test_chat_session_limit_applies_across_ips(limits):
    limits("chat_rate_per_session", 1)
    async with client_for("192.0.2.3") as first, client_for("192.0.2.4") as second:
        assert (
            await first.post(CHAT, json={**IMAGE_MISSING, "session_id": "demo-session"})
        ).status_code == 404
        assert (
            await second.post(CHAT, json={**IMAGE_MISSING, "session_id": " demo-session "})
        ).status_code == 429


async def test_upload_rate_limits_ip_and_optional_session(limits):
    limits("upload_rate_per_ip", 2)
    limits("upload_rate_per_session", 1)
    files = {"file": ("no-image.png", b"bad signature", "image/png")}
    async with client_for("192.0.2.5") as first, client_for("192.0.2.6") as second:
        headers = {"X-Chat-Session-Id": "demo-upload"}
        assert (await first.post(UPLOAD, files=files, headers=headers)).status_code == 415
        assert (await second.post(UPLOAD, files=files, headers=headers)).status_code == 429
        assert (await first.post(UPLOAD, files=files)).status_code == 415
        assert (
            await first.post(UPLOAD, files=files, headers={"X-Chat-Session-Id": "new"})
        ).status_code == 429


async def test_failed_demo_codes_share_a_separate_budget_across_routes(limits):
    limits("demo_access_code", SecretStr("fixture-local-demo"))
    limits("chat_rate_per_ip", 1)
    limits("upload_rate_per_ip", 1)
    data = {**IMAGE_MISSING, "session_id": "demo-auth"}
    files = {"file": ("a.png", b"fake", "image/png")}
    async with client_for("192.0.2.7") as first:
        assert (await first.post(CHAT, json=data)).status_code == 401
        invalid = await first.post(UPLOAD, files=files, headers={"X-Demo-Access-Code": "wrong"})
        assert invalid.status_code == 401
        assert "fixture-local-demo" not in invalid.text

        for _ in range(8):
            assert (await first.post(CHAT, json=data)).status_code == 401
        throttled = await first.post(UPLOAD, files=files)
        assert throttled.status_code == 429
        assert int(throttled.headers["retry-after"]) > 0

        valid_headers = {"X-Demo-Access-Code": "fixture-local-demo"}
        assert (await first.post(CHAT, json=data, headers=valid_headers)).status_code == 404
        assert (await first.post(UPLOAD, files=files, headers=valid_headers)).status_code == 415
        assert (await first.post(CHAT, json=data, headers=valid_headers)).status_code == 429
        assert (await first.post(UPLOAD, files=files, headers=valid_headers)).status_code == 429
        assert (await first.get("/openapi.json")).status_code == 200


async def test_demo_access_code_is_optional(limits):
    limits("demo_access_code", SecretStr(""))
    async with client_for("192.0.2.9") as public:
        data = {**IMAGE_MISSING, "session_id": "public-demo"}
        assert (await public.post(CHAT, json=data)).status_code == 404


async def test_large_content_length_and_chunked_upload_rejected_before_parsing():
    async def chunked_body():
        for _ in range(12):
            yield b"a" * (MAX_UPLOAD_BYTES // 10)

    async with client_for("192.0.2.10") as client:
        too_large = await client.post(CHAT, content=b"{}", headers={"Content-Length": "65537"})
        assert too_large.status_code == 413
        upload = await client.post(
            UPLOAD, content=chunked_body(), headers={"Content-Type": "text/plain"}
        )
        assert upload.status_code == 413
        chat = await client.post(CHAT, json={"session_id": "long-message", "message": "a" * 4001})
        assert chat.status_code == 422


async def test_rate_limit_has_cors_and_retry_after(limits):
    limits("chat_rate_per_ip", 1)
    async with client_for("192.0.2.11") as client:
        headers = {"Origin": "http://localhost:3000"}
        assert (await client.post(CHAT, json={}, headers=headers)).status_code == 422
        response = await client.post(CHAT, json={}, headers=headers)
        assert response.status_code == 429
        assert response.headers["access-control-allow-origin"] == headers["Origin"]
        assert "retry-after" in response.headers["access-control-expose-headers"].lower()


async def test_demo_protection_also_applies_under_a_mount_prefix(limits):
    limits("demo_access_code", SecretStr("fixture-local-demo"))
    parent = FastAPI()
    parent.mount("/demo", app)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=parent, client=("192.0.2.12", 50000)),
        base_url="http://test",
    ) as client:
        response = await client.post(
            f"/demo{CHAT}", json={**IMAGE_MISSING, "session_id": "demo-mounted"}
        )
    assert response.status_code == 401


def test_token_bucket_refills_and_has_bounded_memory():
    from app.services.demo_protection import RateLimiter

    now = 0.0
    limiter = RateLimiter(max_buckets=2, clock=lambda: now)
    first = ("chat", "ip", "192.0.2.1")
    second = ("chat", "ip", "192.0.2.2")
    third = ("chat", "ip", "192.0.2.3")
    assert limiter.consume(first, 2) is None
    assert limiter.consume(first, 2) is None
    assert limiter.consume(first, 2) == 30
    assert limiter.consume(second, 2) is None
    assert limiter.consume(third, 2) is not None
    now = 31.0
    assert limiter.consume(first, 2) is None
    now = 100.0
    assert limiter.consume(third, 2) is None


def test_session_capacity_evicts_oldest_session_without_affecting_ip_buckets():
    from app.services.demo_protection import RateLimiter

    limiter = RateLimiter(max_buckets=2, clock=lambda: 0.0)
    first_ip = ("chat", "ip", "192.0.2.1")
    first_session = ("chat", "session", "first")
    second_session = ("chat", "session", "second")
    assert limiter.consume(first_ip, 1) is None
    assert limiter.consume(first_session, 1) is None
    assert limiter.consume(second_session, 1) is None
    assert limiter.consume(first_session, 1) == 60  # Refresh its LRU position.
    assert limiter.consume(("chat", "session", "third"), 1) is None
    assert limiter.consume(first_session, 1) == 60
    assert limiter.consume(second_session, 1) is None
    assert limiter.consume(first_ip, 1) == 60
    assert limiter.consume(("chat", "ip", "192.0.2.2"), 1) is None
