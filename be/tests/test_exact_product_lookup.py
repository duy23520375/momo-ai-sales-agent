from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool

from app.agent.graph import build_graph
from app.rag import retrieve


class Rows:
    def __init__(self, values):
        self.values = values

    def scalars(self):
        return self

    def all(self):
        return self.values


@pytest.mark.parametrize("query", ["MS-001", "ms-001", "ms001"])
async def test_exact_retrieval_bypasses_embedding_and_returns_single_match(query, monkeypatch):
    product = SimpleNamespace(
        sku="MS-001", name="Chuột ErgoGlide", category="Chuột", brand="Test", price=2150000,
        stock=3, warranty_months=12, description="Chuột không dây.", specs={},
        image_url="/products/MS-001.webp",
    )
    embed = AsyncMock(return_value=[[0.0] * 384])
    monkeypatch.setattr(retrieve, "embed", embed)
    session = AsyncMock()
    # Dòng trả về: (product, nguồn, thứ hạng, cạnh GraphRAG) — gộp trong 1 câu SQL.
    session.execute.side_effect = [Rows([(product, 2, 1, None)])]

    results = await retrieve.search_products(session, query)

    assert [item["sku"] for item in results] == ["MS-001"]
    embed.assert_not_awaited()
    session.execute.assert_awaited_once()
    statement = session.execute.await_args_list[0].args[0]
    assert "products.sku = :sku_1" in str(statement)
    assert statement.compile().params["sku_1"] == "MS-001"


@pytest.mark.parametrize("question", [
    "ms001",
    "Cho mình thông tin sản phẩm ms-001.",
    "Cho xem ảnh ms001",
    "MS-001 giá bao nhiêu và còn hàng không?",
])
async def test_exact_product_questions_work_without_llm(question):
    item = {"sku": "MS-001", "name": "Chuột ErgoGlide", "price": 2150000, "stock": 3,
            "warranty_months": 12, "image_url": "/products/MS-001.webp"}
    seen = []

    @tool
    async def search_products(query: str) -> dict:
        """Tra cứu một sản phẩm theo mã."""
        seen.append(query)
        return {"ok": True, "items": [item], "artifact": {"type": "products", "items": [item]}}

    llm = SimpleNamespace(ainvoke=AsyncMock(side_effect=RuntimeError("provider unavailable")))
    graph = build_graph(llm=llm, tools_by_name={"search_products": search_products})
    result = await graph.ainvoke(
        {"messages": [HumanMessage(content=question)], "turn_id": "sku-test"},
        config={"configurable": {"thread_id": "sku-test"}},
    )

    assert seen == ["MS-001"]
    llm.ainvoke.assert_not_awaited()
    assert result["guard_result"]["passed"]
    assert "MS-001" in result["messages"][-1].content
    assert "2.150.000" in result["messages"][-1].content


async def test_unknown_sku_has_no_semantic_substitute(monkeypatch):
    embed = AsyncMock()
    monkeypatch.setattr(retrieve, "embed", embed)
    session = AsyncMock()
    session.execute.return_value = Rows([])
    assert await retrieve.search_products(session, "ms999") == []
    embed.assert_not_awaited()
    session.execute.assert_awaited_once()


async def test_chats_report_when_requested_sku_does_not_exist():
    @tool
    async def search_products(query: str) -> dict:
        """Tra cứu một sản phẩm theo mã."""
        assert query == "MS-999"
        return {"ok": True, "items": []}

    llm = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content="Chờ em xem ạ.")))
    graph = build_graph(llm=llm, tools_by_name={"search_products": search_products})
    result = await graph.ainvoke(
        {"messages": [HumanMessage(content="Sản phẩm mã MS-999 có không?")], "turn_id": "missing"},
        config={"configurable": {"thread_id": "missing"}},
    )

    llm.ainvoke.assert_not_awaited()
    assert result["guard_result"]["passed"]
    assert "chưa tìm thấy mã sản phẩm" in result["messages"][-1].content


@pytest.mark.parametrize("question", [
    "Báo giá trả góp MS-001",
    "Tôi muốn mua MS-001, giá bao nhiêu?",
    "So sánh MS-001 với MS-002",
    "Mẫu thay thế cho MS-001",
    "MS-001 có tương thích với MacBook không?",
])
async def test_product_related_business_requests_still_use_the_regular_agent(question):
    @tool
    async def search_products(query: str) -> dict:
        """Tra cứu sản phẩm."""
        pytest.fail("Unexpected forced search")

    llm = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content="Dạ em sẽ hỗ trợ ạ.")))
    graph = build_graph(llm=llm, tools_by_name={"search_products": search_products})
    await graph.ainvoke(
        {"messages": [HumanMessage(content=question)], "turn_id": "other"},
        config={"configurable": {"thread_id": "other"}},
    )
    llm.ainvoke.assert_awaited_once()
