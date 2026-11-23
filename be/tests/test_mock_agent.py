from typing import Any

from langchain_core.messages import HumanMessage
from langchain_core.tools import tool

from app.agent.graph import build_graph
from app.agent.llm import MockLLM


@tool
async def search_products(
    query: str,
    category: str | None = None,
    max_price: int | None = None,
) -> dict[str, Any]:
    """Mocked catalog search tool for unit test."""
    item = {
        "sku": "KB-001",
        "name": "Bàn phím cơ KeyFlow K2 Pro",
        "price": 1_890_000,
        "stock": 18,
        "image_url": None,
        "related": [{"sku": "WR-001", "name": "Kê tay gỗ óc chó"}],
    }
    return {
        "ok": True,
        "items": [item],
        "artifact": {"type": "products", "items": [item]},
    }


async def test_mock_agent_turn_runs_tool_and_passes_guardrail():
    graph = build_graph(
        llm=MockLLM(),
        tools_by_name={"search_products": search_products},
    )
    result = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="tư vấn bàn phím cơ cho macbook")],
            "turn_id": "turn-test-1",
            "guard_retries": 0,
        },
        config={"configurable": {"thread_id": "thread-test-1"}, "recursion_limit": 25},
    )
    final_msg = result["messages"][-1].content
    assert "[MOCK]" in final_msg
    assert "KB-001" in final_msg
    assert result["guard_result"]["passed"] is True
    assert result["guard_result"]["violations"] == []
