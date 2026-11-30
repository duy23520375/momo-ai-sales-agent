"""Mỗi lượt tra cứu GraphRAG chỉ được tốn 1 lượt đi về DB (giảm độ trễ khi DB ở xa)."""

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from app import db
from app.agent.tools import catalog
from app.rag import retrieve


def _product(sku: str, name: str, stock: int = 5, price: int = 1_000_000) -> SimpleNamespace:
    return SimpleNamespace(
        sku=sku, name=name, category="Bàn phím cơ", brand="Test", price=price, stock=stock,
        warranty_months=12, description="Mô tả.", specs={}, image_url=f"/products/{sku}.webp",
    )


class _Result:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def all(self) -> list[tuple[Any, ...]]:
        return list(self._rows)


class _Session:
    def __init__(self, *batches: list[tuple[Any, ...]]) -> None:
        self._batches = list(batches)
        self.statements: list[Any] = []

    async def execute(self, stmt: Any) -> _Result:
        self.statements.append(stmt)
        return _Result(self._batches.pop(0) if self._batches else [])


@pytest.fixture
def embed(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    mock = AsyncMock(return_value=[[0.1] * 384])
    monkeypatch.setattr(retrieve, "embed", mock)
    return mock


async def test_hybrid_search_uses_one_statement_and_builds_graph(embed: AsyncMock) -> None:
    kb1, kb2, kb3 = _product("KB-001", "KeyFlow K2"), _product("KB-002", "KeyFlow K3"), _product(
        "KB-003", "TypeLite", stock=0
    )
    edges_kb1 = [
        ["product", "WR-001", "accessory", "Kê tay gỗ"],
        ["product", "WR-001", "accessory", "Kê tay gỗ"],  # cạnh trùng → chỉ giữ 1
        ["faq", "4", "faq", None],
        ["product", "GONE-1", "accessory", None],  # sản phẩm đích không còn → bỏ
    ]
    session = _Session(
        [
            (kb1, 0, 1, edges_kb1),
            (kb2, 0, 2, None),
            (kb3, 1, 1, [["faq", "7", "faq", None]]),
            (kb1, 1, 2, edges_kb1),
        ]
    )

    results = await retrieve.search_products(session, "bàn phím mac", category="keyboard", k=5)

    assert len(session.statements) == 1
    embed.assert_awaited_once()
    assert [r["sku"] for r in results] == ["KB-001", "KB-002", "KB-003"]
    assert results[0]["related"] == [{"sku": "WR-001", "name": "Kê tay gỗ", "rel": "accessory"}]
    assert results[0]["faq_ids"] == ["4"]
    assert results[1]["related"] == [] and results[1]["faq_ids"] == []
    assert results[2]["faq_ids"] == ["7"]
    sql = str(session.statements[0])
    assert "kb_edges" in sql and "UNION ALL" in sql


async def test_category_fallback_reuses_embedding(embed: AsyncMock) -> None:
    hub = _product("HUB-001", "PortLink Hub")
    session = _Session([], [(hub, 1, 1, None)])

    results = await retrieve.search_products(session, "hub usb-c", category="Tai nghe")

    assert [r["sku"] for r in results] == ["HUB-001"]
    assert len(session.statements) == 2
    embed.assert_awaited_once()


async def test_embedder_down_still_runs_single_keyword_statement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        retrieve, "embed", AsyncMock(side_effect=httpx.ConnectError("embedder down"))
    )
    session = _Session([(_product("KB-001", "KeyFlow K2"), 1, 1, None)])

    results = await retrieve.search_products(session, "keyflow")

    assert [r["sku"] for r in results] == ["KB-001"]
    assert len(session.statements) == 1
    assert "<=>" not in str(session.statements[0])


async def test_exact_sku_lookup_is_one_statement_without_embedding(embed: AsyncMock) -> None:
    session = _Session([(_product("MS-001", "ErgoGlide"), 2, 1, [["faq", "3", "faq", None]])])

    results = await retrieve.search_products(session, "ms001")

    assert [r["sku"] for r in results] == ["MS-001"]
    assert results[0]["faq_ids"] == ["3"]
    assert len(session.statements) == 1
    embed.assert_not_awaited()


async def test_faq_search_uses_one_statement(embed: AsyncMock) -> None:
    f1 = SimpleNamespace(id=1, topic="bao_hanh", question="Bảo hành?", answer="12 tháng.")
    f2 = SimpleNamespace(id=4, topic="tra_gop", question="Trả góp?", answer="0%.")
    session = _Session([(f1, 0, 1), (f2, 0, 2), (f2, 1, 1)])

    results = await retrieve.search_faqs(session, "bảo hành", k=3)

    assert len(session.statements) == 1
    assert [r["id"] for r in results] == [4, 1]


def test_read_session_skips_begin_and_rollback() -> None:
    bind = db.ReadSessionLocal.kw["bind"]
    assert bind.get_execution_options()["isolation_level"] == "AUTOCOMMIT"


async def test_catalog_tools_use_read_only_session(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []

    class _Ctx:
        async def __aenter__(self) -> object:
            opened.append("read")
            return object()

        async def __aexit__(self, *_: Any) -> bool:
            return False

    monkeypatch.setattr(catalog, "ReadSessionLocal", lambda: _Ctx())
    monkeypatch.setattr(catalog, "rag_search_products", AsyncMock(return_value=[]))
    monkeypatch.setattr(catalog, "rag_search_faqs", AsyncMock(return_value=[]))

    assert (await catalog.search_products.ainvoke({"query": "hub"}))["ok"] is True
    assert (await catalog.search_faq.ainvoke({"query": "bảo hành"}))["ok"] is True
    assert opened == ["read", "read"]
