from fastapi import APIRouter
from sqlalchemy import text

from app.config import settings
from app.db import SessionLocal
from app.rag.embedder_client import check_embedder_health
from app.schemas import HealthResponse

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    db_ok = False
    try:
        async with SessionLocal() as session:
            await session.execute(text("SELECT 1"))
            db_ok = True
    except Exception:
        db_ok = False

    embedder_ok = await check_embedder_health()
    overall = "ok" if (db_ok and embedder_ok) else "degraded"
    return HealthResponse(
        status=overall,
        db="ok" if db_ok else "error",
        embedder="ok" if embedder_ok else "error",
        llm_mode=settings.llm_mode_effective,
    )
