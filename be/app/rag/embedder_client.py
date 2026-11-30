import time
from collections import OrderedDict
from typing import Literal

import httpx

from app.config import settings

EmbedKind = Literal["query", "passage"]

_QUERY_CACHE_MAX = 256
_CIRCUIT_COOLDOWN_SECONDS = 15.0

_client: httpx.AsyncClient | None = None
_client_base_url: str = ""
_query_cache: OrderedDict[tuple[str, str], list[float]] = OrderedDict()
_circuit_open_until: float = 0.0


def _get_client(base_url: str) -> httpx.AsyncClient:
    global _client, _client_base_url
    if _client is None or _client.is_closed or _client_base_url != base_url:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=2.0, read=6.0, write=5.0, pool=2.0),
            limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
        )
        _client_base_url = base_url
    return _client


async def close_embedder_client() -> None:
    global _client, _client_base_url
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None
    _client_base_url = ""


def reset_embedder_cache() -> None:
    global _circuit_open_until
    _query_cache.clear()
    _circuit_open_until = 0.0


async def embed(texts: list[str], kind: EmbedKind = "passage") -> list[list[float]]:
    global _circuit_open_until
    if not texts:
        return []

    base_url = settings.embedder_url.rstrip("/")
    if kind == "query" and len(texts) == 1:
        norm_key = (base_url, " ".join(texts[0].strip().lower().split()))
        cached = _query_cache.get(norm_key)
        if cached is not None:
            _query_cache.move_to_end(norm_key)
            return [list(cached)]
    else:
        norm_key = None

    now = time.monotonic()
    if kind == "query" and now < _circuit_open_until:
        raise httpx.ConnectError("Embedder circuit breaker is open")

    url = f"{base_url}/embed"
    client = _get_client(base_url)
    try:
        resp = await client.post(url, json={"texts": texts, "kind": kind})
        resp.raise_for_status()
        payload = resp.json()
        vectors: list[list[float]] = payload["vectors"]
    except httpx.RequestError:
        if kind == "query":
            _circuit_open_until = time.monotonic() + _CIRCUIT_COOLDOWN_SECONDS
        raise

    _circuit_open_until = 0.0
    if norm_key is not None and len(vectors) == 1:
        _query_cache[norm_key] = list(vectors[0])
        if len(_query_cache) > _QUERY_CACHE_MAX:
            _query_cache.popitem(last=False)
    return vectors


async def check_embedder_health() -> bool:
    base_url = settings.embedder_url.rstrip("/")
    url = f"{base_url}/health"
    try:
        client = _get_client(base_url)
        resp = await client.get(url, timeout=3.0)
        if resp.status_code != 200:
            return False
        data = resp.json()
        return data.get("status") == "ok" and int(data.get("dim", 0)) == settings.embed_dim
    except Exception:
        return False
