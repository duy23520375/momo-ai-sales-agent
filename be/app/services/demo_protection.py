import hmac
from collections import OrderedDict, defaultdict
from collections.abc import Callable
from ipaddress import IPv6Address, ip_address
from math import ceil
from time import monotonic

from fastapi import HTTPException, Request
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import settings
from app.schemas import ChatRequest
from app.services.upload_store import MAX_UPLOAD_BYTES

CHAT_BODY_BYTES = 64 * 1024
UPLOAD_BODY_BYTES = MAX_UPLOAD_BYTES + 64 * 1024
SESSION_ID_LENGTH = 128
DEMO_CODE_LENGTH = 128
DEMO_AUTH_FAILURES_PER_MINUTE = 10
WINDOW_SECONDS = 60


class RateLimiter:
    """Per-worker token buckets with idle expiry and separate capacity per scope."""

    def __init__(self, *, max_buckets: int = 4096, clock: Callable[[], float] = monotonic):
        self.max_buckets = max_buckets
        self.clock = clock
        self.buckets: defaultdict[str, OrderedDict[tuple[str, str, str], tuple[float, float]]]
        self.buckets = defaultdict(OrderedDict)

    def consume(self, key: tuple[str, str, str], per_minute: int) -> int | None:
        now = self.clock()
        scope = key[1]
        buckets = self.buckets[scope]
        while buckets:
            oldest = next(iter(buckets.values()))[1]
            if now - oldest < WINDOW_SECONDS:
                break
            buckets.popitem(last=False)

        bucket = buckets.pop(key, None)
        if bucket is None and len(buckets) >= self.max_buckets:
            if scope != "session":
                oldest = next(iter(buckets.values()))[1]
                return max(1, ceil(WINDOW_SECONDS - (now - oldest)))
            # Session IDs are client-chosen. Reclaim room without evicting IP limits.
            buckets.popitem(last=False)

        rate = per_minute / WINDOW_SECONDS
        tokens, updated = bucket if bucket is not None else (float(per_minute), now)
        tokens = min(per_minute, tokens + (now - updated) * rate)
        if tokens < 1:
            buckets[key] = (tokens, now)
            return max(1, ceil((1 - tokens) / rate))
        buckets[key] = (tokens - 1, now)
        return None


def enforce_rate(limiter: RateLimiter, key: tuple[str, str, str], budget: int) -> None:
    delay = limiter.consume(key, budget)
    if delay is not None:
        raise HTTPException(
            status_code=429,
            detail=f"Bạn gửi yêu cầu quá nhanh. Vui lòng thử lại sau {delay} giây.",
            headers={"Retry-After": str(delay)},
        )


async def limit_chat_session(req: ChatRequest, request: Request) -> None:
    enforce_rate(
        request.app.state.demo_rate_limiter,
        ("chat", "session", req.session_id.strip()),
        settings.chat_rate_per_session,
    )


def client_ip(scope: Scope) -> str:
    # Uvicorn applies configured trusted proxy rules before setting the ASGI client.
    client = scope.get("client")
    if client is None:
        return "unknown"
    try:
        address = ip_address(client[0])
    except ValueError:
        return "unknown"
    if isinstance(address, IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(IPv6Address(int(address) >> 64 << 64)) + "/64"
    return str(address)


class DemoProtectionMiddleware:
    def __init__(self, app: ASGIApp, *, limiter: RateLimiter):
        self.app = app
        self.limiter = limiter

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return

        path = scope["path"]
        root = scope.get("root_path", "")
        if root and path.startswith(root + "/"):
            path = path[len(root) :]
        if path == "/api/chat/stream":
            route, budget, body_limit = "chat", settings.chat_rate_per_ip, CHAT_BODY_BYTES
        elif path == "/api/uploads":
            route, budget, body_limit = "upload", settings.upload_rate_per_ip, UPLOAD_BODY_BYTES
        else:
            await self.app(scope, receive, send)
            return

        try:
            ip = client_ip(scope)
            headers = Headers(scope=scope)
            expected = settings.demo_access_code.get_secret_value()
            if expected:
                codes = headers.getlist("X-Demo-Access-Code")
                if (
                    len(codes) != 1
                    or len(codes[0]) > DEMO_CODE_LENGTH
                    or not hmac.compare_digest(codes[0].encode(), expected.encode())
                ):
                    enforce_rate(
                        self.limiter, ("demo", "auth_fail", ip), DEMO_AUTH_FAILURES_PER_MINUTE
                    )
                    raise HTTPException(401, "Vui lòng nhập mã truy cập demo hợp lệ.")

            enforce_rate(self.limiter, (route, "ip", ip), budget)
            if route == "upload":
                session = headers.get("X-Chat-Session-Id", "").strip()
                if len(session) > SESSION_ID_LENGTH:
                    raise HTTPException(422, "Mã phiên chat không hợp lệ.")
                if session:
                    enforce_rate(
                        self.limiter, (route, "session", session), settings.upload_rate_per_session
                    )

            too_large = HTTPException(413, "Yêu cầu vượt quá dung lượng cho phép.")
            length = headers.get("Content-Length", "")
            if (
                length.isascii()
                and length.isdecimal()
                and (len(length) > 12 or int(length) > body_limit)
            ):
                raise too_large
            body = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                if len(body) + len(chunk) > body_limit:
                    raise too_large
                body.extend(chunk)
                if not message.get("more_body", False):
                    break
        except HTTPException as exc:
            response = JSONResponse({"detail": exc.detail}, exc.status_code, headers=exc.headers)
            await response(scope, receive, send)
            return

        received = False

        async def replay() -> Message:
            nonlocal received
            if received:
                return await receive()
            received = True
            content = bytes(body)
            body.clear()
            return {"type": "http.request", "body": content, "more_body": False}

        await self.app(scope, replay, send)
