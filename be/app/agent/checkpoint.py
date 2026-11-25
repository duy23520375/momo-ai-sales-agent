import asyncio
import logging
import os
import sys
from typing import Any

from langgraph.checkpoint.memory import MemorySaver

from app.config import settings

logger = logging.getLogger(__name__)

_active_checkpointer: Any = MemorySaver()
_pool: Any | None = None


def normalize_psycopg_conninfo(database_url: str) -> str:
    """Chuyển đổi SQLAlchemy DATABASE_URL sang PostgreSQL conninfo chuẩn cho psycopg."""
    cleaned = (database_url or "").strip()
    if not cleaned:
        return ""
    if cleaned.startswith("postgresql+asyncpg://"):
        return f"postgresql://{cleaned[len('postgresql+asyncpg://') :]}"
    if cleaned.startswith("postgresql+psycopg://"):
        return f"postgresql://{cleaned[len('postgresql+psycopg://') :]}"
    if cleaned.startswith("postgres://"):
        return f"postgresql://{cleaned[len('postgres://') :]}"
    if cleaned.startswith("postgresql://"):
        return cleaned
    return ""


def _clear_graph_cache() -> None:
    from app.agent.graph import get_graph

    get_graph.cache_clear()


def _load_postgres_deps() -> tuple[Any, Any, Any]:
    """Import psycopg / AsyncPostgresSaver lười để giữ đường chạy offline an toàn."""
    try:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import AsyncConnectionPool
    except ImportError:
        if sys.platform != "win32":
            raise
        os.environ["PSYCOPG_IMPL"] = "python"
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import AsyncConnectionPool
    return dict_row, AsyncConnectionPool, AsyncPostgresSaver


def get_checkpointer() -> Any:
    """Trả về checkpointer đang kích hoạt cho LangGraph (Postgres hoặc MemorySaver fallback)."""
    return _active_checkpointer


async def init_checkpointer(database_url: str | None = None) -> Any:
    """Khởi tạo AsyncPostgresSaver nếu kết nối được Postgres; ngược lại giữ MemorySaver."""
    global _active_checkpointer, _pool

    if _pool is not None:
        try:
            await _pool.close()
        except Exception:
            logger.warning("Failed to close previous checkpointer pool", exc_info=True)
        _pool = None

    raw_url = database_url if database_url is not None else settings.database_url
    conninfo = normalize_psycopg_conninfo(raw_url)
    if not conninfo:
        _active_checkpointer = MemorySaver()
        _clear_graph_cache()
        return _active_checkpointer

    try:
        loop_name = type(asyncio.get_running_loop()).__name__
    except RuntimeError:
        loop_name = ""
    if sys.platform == "win32" and "Proactor" in loop_name:
        logger.warning(
            "Windows ProactorEventLoop không tương thích psycopg async; dùng MemorySaver fallback."
        )
        _active_checkpointer = MemorySaver()
        _clear_graph_cache()
        return _active_checkpointer

    pool: Any | None = None
    try:
        dict_row, async_connection_pool_cls, async_postgres_saver_cls = _load_postgres_deps()
        pool = async_connection_pool_cls(
            conninfo=conninfo,
            min_size=1,
            max_size=10,
            open=False,
            kwargs={
                "autocommit": True,
                "prepare_threshold": 0,
                "row_factory": dict_row,
            },
        )
        await pool.open(wait=True, timeout=5.0)
        saver = async_postgres_saver_cls(pool)
        await saver.setup()
        _pool = pool
        _active_checkpointer = saver
        _clear_graph_cache()
        return saver
    except Exception:
        logger.warning(
            "Không thể khởi tạo AsyncPostgresSaver; fallback về MemorySaver.",
            exc_info=True,
        )
        if pool is not None:
            try:
                await pool.close()
            except Exception:
                pass
        _pool = None
        _active_checkpointer = MemorySaver()
        _clear_graph_cache()
        return _active_checkpointer


async def close_checkpointer() -> None:
    """Đóng connection pool của Postgres checkpointer khi FastAPI shutdown."""
    global _active_checkpointer, _pool

    if _pool is not None:
        try:
            await _pool.close()
        except Exception:
            logger.warning("Lỗi khi đóng Postgres checkpointer pool", exc_info=True)
    _pool = None
    _active_checkpointer = MemorySaver()
    _clear_graph_cache()
