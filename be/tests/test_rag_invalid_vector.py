"""Embedder trả HTTP 200 nhưng vector hỏng: GraphRAG phải bỏ nhánh vector và vẫn chạy từ khóa."""

import math
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql

from app.config import settings
from app.rag import retrieve


@pytest.mark.parametrize(
    "vector",
    [
        ["x"] * 384,
        [0.1] * 10,
        [math.nan] + [0.1] * 383,
        [math.inf] + [0.1] * 383,
        [True] * 384,
        None,
        "not-a-list",
    ],
)
async def test_invalid_vector_is_dropped(monkeypatch: pytest.MonkeyPatch, vector: Any) -> None:
    async def _embed(_texts: list[str], kind: str = "passage") -> list[Any]:
        return [vector]

    monkeypatch.setattr(retrieve, "embed", _embed)
    assert await retrieve._embed_query("usb") is None


async def test_valid_vector_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _embed(_texts: list[str], kind: str = "passage") -> list[Any]:
        return [[0.5] * settings.embed_dim]

    monkeypatch.setattr(retrieve, "embed", _embed)
    assert await retrieve._embed_query("usb") == [0.5] * settings.embed_dim


async def test_keyword_branch_runs_when_vector_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[Any] = []

    async def _embed(_texts: list[str], kind: str = "passage") -> list[Any]:
        return [["x"] * settings.embed_dim]

    class _Result:
        def all(self) -> list[Any]:
            return []

    class _Session:
        async def execute(self, stmt: Any) -> _Result:
            captured.append(stmt)
            return _Result()

    monkeypatch.setattr(retrieve, "embed", _embed)
    assert await retrieve.search_products(_Session(), "usb") == []
    sql = str(captured[0].compile(dialect=postgresql.dialect()))
    assert "ILIKE" in sql.upper()
    assert "<=>" not in sql  # không đưa vector hỏng vào câu SQL
