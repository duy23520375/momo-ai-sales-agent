import httpx

from app.config import settings


async def embed(texts: list[str]) -> list[list[float]]:
    url = f"{settings.embedder_url.rstrip('/')}/embed"
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(url, json={"texts": texts})
        resp.raise_for_status()
        payload = resp.json()
        return payload["vectors"]


async def check_embedder_health() -> bool:
    url = f"{settings.embedder_url.rstrip('/')}/health"
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                return False
            data = resp.json()
            return data.get("status") == "ok" and int(data.get("dim", 0)) == settings.embed_dim
    except Exception:
        return False
