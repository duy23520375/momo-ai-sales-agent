from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from app.agent.graph import build_graph


async def test_approved_draft_quote_is_bound_to_session_and_confirmed_checkout():
    seen_configs: dict[str, list[dict[str, Any]]] = {
        "quote": [], "approval": [], "order": [],
    }
    fetched_sessions: list[str] = []
    items = [{"sku": "MS-005", "qty": 1}]
    session_id = "draft-discount-session"
    approval_code = "AP-0015"

    @tool("calculate_quote")
    async def quote_tool(config: RunnableConfig) -> dict[str, Any]:
        """Quote the requested item."""
        seen_configs["quote"].append(dict(config["configurable"]))
        approved = len(seen_configs["quote"]) > 1
        return {
            "ok": True,
            "lines": [*items],
            "warnings": [],
            "total": 1_657_500 if approved else 1_950_000,
            **({"approval_code": approval_code} if approved else {}),
        }

    @tool("request_owner_approval")
    async def approval_tool(kind: str, config: RunnableConfig) -> dict[str, Any]:
        """Request an owner decision."""
        seen_configs["approval"].append(dict(config["configurable"]))
        return {
            "ok": True,
            "code": approval_code,
            "approval": {
                "code": approval_code, "approval_kind": kind, "order_code": None,
            },
        }

    @tool("create_order_with_qr")
    async def order_tool(
        items: list[dict[str, Any]], confirmed_by_user: bool, config: RunnableConfig,
    ) -> dict[str, Any]:
        """Create the confirmed order."""
        seen_configs["order"].append(dict(config["configurable"]))
        return {"ok": True, "order_code": "DH-0022", "total": 1_657_500}

    async def load_approved(session: str) -> list[tuple[str, int]]:
        fetched_sessions.append(session)
        return [(approval_code, 15)]

    replies = iter([
        AIMessage(content="", tool_calls=[
            {"name": "calculate_quote", "args": {}, "id": "initial-quote"},
            {"name": "request_owner_approval", "args": {"kind": "b2b_discount"}, "id": "approval"},
        ]),
        AIMessage(content="Đã gửi yêu cầu duyệt AP-0015 cho MS-005."),
        AIMessage(content="", tool_calls=[
            {"name": "calculate_quote", "args": {}, "id": "approved-quote"},
        ]),
        AIMessage(content="Tổng đơn MS-005 là 1.657.500đ. Anh/chị xác nhận chốt đơn nhé?"),
        AIMessage(content="", tool_calls=[
            {"name": "create_order_with_qr", "args": {
                "items": items, "confirmed_by_user": True,
            }, "id": "order"},
        ]),
        AIMessage(content="Đã tạo đơn DH-0022 với tổng tiền 1.657.500đ."),
    ])
    system_prompts: list[str] = []

    class ScriptedModel:
        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            system_prompts.append(str(messages[0].content))
            return next(replies)

    graph = build_graph(
        llm=ScriptedModel(),
        tools_by_name={tool_.name: tool_ for tool_ in (quote_tool, approval_tool, order_tool)},
        draft_discount_fetcher=load_approved,
    )
    config = {"configurable": {"thread_id": session_id}}
    for turn_id, message in [
        ("draft", "Báo giá MS-005 rồi xin duyệt giảm 15%"),
        ("requote", "Cho mình mã QR"),
        ("confirm", "Xác nhận"),
    ]:
        await graph.ainvoke(
            {"turn_id": turn_id, "messages": [HumanMessage(content=message)], "guard_retries": 0},
            config=config,
        )

    assert fetched_sessions == [session_id, session_id]
    assert approval_code in system_prompts[2]
    assert "đã duyệt 15%" in system_prompts[2]
    assert "đã duyệt 15%" in system_prompts[-1]
    assert all(config["chat_session_id"] == session_id for config in seen_configs["quote"])
    assert seen_configs["approval"][0]["discount_draft_items"] == items
    assert seen_configs["order"][0]["confirmed_quote_approval_code"] == approval_code
    assert seen_configs["order"][0]["confirmed_quote_total"] == 1_657_500
