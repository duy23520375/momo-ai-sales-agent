import ssl
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

_STRIP_ASYNCPG_QUERY_KEYS = frozenset(
    {"sslmode", "ssl", "channel_binding", "uselibpqcompat", "gssencmode"}
)


def normalize_asyncpg_engine_config(database_url: str) -> tuple[str, dict[str, Any]]:
    """Chuẩn hóa DATABASE_URL (kể cả chuỗi Neon có sslmode/channel_binding) cho asyncpg."""
    raw = (database_url or "").strip()
    if raw.startswith("postgres://"):
        raw = f"postgresql+asyncpg://{raw[len('postgres://') :]}"
    elif raw.startswith("postgresql://"):
        raw = f"postgresql+asyncpg://{raw[len('postgresql://') :]}"
    elif raw.startswith("postgresql+psycopg://"):
        raw = f"postgresql+asyncpg://{raw[len('postgresql+psycopg://') :]}"

    parts = urlsplit(raw)
    query_pairs = parse_qsl(parts.query, keep_blank_values=True)
    connect_args: dict[str, Any] = {}

    ssl_mode = ""
    kept_pairs: list[tuple[str, str]] = []
    for key, val in query_pairs:
        low_key = key.lower()
        if low_key in {"sslmode", "ssl"} and val.strip():
            ssl_mode = val.strip().lower()
        if low_key in _STRIP_ASYNCPG_QUERY_KEYS:
            continue
        kept_pairs.append((key, val))

    if ssl_mode in {"verify-full", "verify-ca"}:
        ctx = ssl.create_default_context()
        if ssl_mode == "verify-ca":
            ctx.check_hostname = False
        connect_args["ssl"] = ctx
    elif ssl_mode in {"require", "prefer", "true", "1", "yes"}:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        connect_args["ssl"] = ctx
    elif ssl_mode in {"disable", "false", "0", "no"}:
        connect_args["ssl"] = False

    hostname = (parts.hostname or "").lower()
    if "-pooler." in hostname or "pooler." in hostname:
        # PgBouncer transaction-mode pooler (Neon/Supabase) không hỗ trợ prepared statement cache.
        connect_args["statement_cache_size"] = 0

    normalized_url = urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(kept_pairs), parts.fragment)
    )
    return normalized_url, connect_args


_engine_url, _engine_connect_args = normalize_asyncpg_engine_config(settings.database_url)
engine = create_async_engine(
    _engine_url,
    connect_args=_engine_connect_args,
    pool_size=10,
    max_overflow=20,
    pool_recycle=300,
    pool_use_lifo=True,
)
SessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
# Phiên chỉ-đọc (tra cứu catalog/FAQ): AUTOCOMMIT bỏ được BEGIN + ROLLBACK, tiết kiệm 2 lượt
# đi về mạng mỗi lần tra cứu khi DB ở xa. Dùng chung pool với `engine`; KHÔNG dùng để ghi.
read_engine = engine.execution_options(isolation_level="AUTOCOMMIT")
ReadSessionLocal = async_sessionmaker(
    bind=read_engine, class_=AsyncSession, expire_on_commit=False
)


class Base(DeclarativeBase):
    pass


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session
