from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agent.checkpoint import close_checkpointer, init_checkpointer
from app.api.admin import router as admin_router
from app.api.approval_webhook import router as approval_webhook_router
from app.api.approvals import router as approvals_router
from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.health import router as health_router
from app.api.payments import router as payments_router
from app.api.products import router as products_router
from app.api.uploads import router as uploads_router
from app.config import settings
from app.rag.embedder_client import close_embedder_client
from app.services.demo_protection import DemoProtectionMiddleware, RateLimiter


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await init_checkpointer()
    try:
        yield
    finally:
        await close_embedder_client()
        await close_checkpointer()


app = FastAPI(title="MoMo AI Sales Agent API", version="0.1.0", lifespan=lifespan)
app.state.demo_rate_limiter = RateLimiter()
app.add_middleware(DemoProtectionMiddleware, limiter=app.state.demo_rate_limiter)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Retry-After"],
)

app.include_router(health_router)
app.include_router(auth_router)
app.include_router(products_router)
app.include_router(chat_router)
app.include_router(approvals_router)
app.include_router(admin_router)
app.include_router(payments_router)
app.include_router(approval_webhook_router)
app.include_router(uploads_router)
