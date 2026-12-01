"""GLM đôi khi trả lời gọi tool dạng chữ (<arg_key>…</tool_call>) thay vì `tool_calls` chuẩn.

Agent phải tự chuyển lại thành tool call thật, không được gửi markup đó cho khách.
"""

from typing import Any

import httpx
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool

from app.agent.graph import build_graph
from app.agent.llm import recover_text_tool_calls
from app.agent.tools import TOOLS_BY_NAME
from app.config import settings
from app.main import app

LEAKED = (
    "verify_payment_receipt\n\n"
    "<arg_key>image_ref</arg_key>\n<arg_value>img_47c3683e5313419dbe22a244</arg_value>\n"
    "<arg_key>order_code</arg_key>\n<arg_value>DH-0009</arg_value>\n"
    "<arg_key>phone</arg_key>\n<arg_value>0839070805</arg_value>\n"
    "</tool_call>"
)
ALLOWED = {
    name: TOOLS_BY_NAME[name]
    for name in ("verify_payment_receipt", "search_products", "calculate_quote")
}
UNKNOWN_BLOCK = (
    "Dạ em xem ảnh rồi ạ.\n<tool_call>drop_tables\n<arg_key>table</arg_key>"
    "<arg_value>orders</arg_value>\n</tool_call>"
)


def test_recovers_leaked_call_without_opening_tag() -> None:
    fixed = recover_text_tool_calls(AIMessage(content=LEAKED), ALLOWED)
    assert fixed.content == ""
    assert len(fixed.tool_calls) == 1
    call = fixed.tool_calls[0]
    assert call["name"] == "verify_payment_receipt"
    assert call["args"] == {
        "image_ref": "img_47c3683e5313419dbe22a244",
        "order_code": "DH-0009",
        "phone": "0839070805",  # số 0 đầu phải giữ nguyên dạng chuỗi
    }
    assert call["id"]


def test_keeps_preamble_and_parses_json_values_and_multiple_calls() -> None:
    text = (
        "Dạ em kiểm tra ngay ạ.\n<tool_call>search_products\n"
        "<arg_key>query</arg_key><arg_value>bàn phím</arg_value>\n"
        "<arg_key>max_price</arg_key><arg_value>2000000</arg_value>\n</tool_call>\n"
        "<tool_call>calculate_quote\n<arg_key>items</arg_key>"
        '<arg_value>[{"sku": "KB-001", "qty": 2}]</arg_value>\n'
        "<arg_key>installment_months</arg_key><arg_value>6</arg_value></tool_call>"
    )
    fixed = recover_text_tool_calls(AIMessage(content=text), ALLOWED)
    assert fixed.content == "Dạ em kiểm tra ngay ạ."
    assert [c["name"] for c in fixed.tool_calls] == ["search_products", "calculate_quote"]
    assert fixed.tool_calls[0]["args"] == {"query": "bàn phím", "max_price": 2000000}
    assert fixed.tool_calls[1]["args"] == {
        "items": [{"sku": "KB-001", "qty": 2}],
        "installment_months": 6,
    }


def test_leaves_normal_and_structured_replies_untouched() -> None:
    normal = AIMessage(content="Dạ bàn phím KB-001 giá 1.890.000đ ạ.")
    assert recover_text_tool_calls(normal, ALLOWED) is normal
    structured = AIMessage(
        content="", tool_calls=[{"name": "search_products", "args": {"query": "x"}, "id": "1"}]
    )
    assert recover_text_tool_calls(structured, ALLOWED) is structured


def test_strips_unknown_tool_markup_instead_of_leaking_it() -> None:
    fixed = recover_text_tool_calls(AIMessage(content=UNKNOWN_BLOCK), ALLOWED)
    assert fixed.tool_calls == []
    assert fixed.content == "Dạ em xem ảnh rồi ạ."
    only_unknown = recover_text_tool_calls(
        AIMessage(content=LEAKED.replace("verify_payment_receipt", "drop_tables")), ALLOWED
    )
    assert only_unknown.tool_calls == []
    assert "<arg_" not in only_unknown.content and "tool_call" not in only_unknown.content
    assert only_unknown.content  # câu an toàn thay vì chuỗi rỗng
    stray = recover_text_tool_calls(AIMessage(content="Dạ <arg_value>x</arg_value> ạ"), ALLOWED)
    assert stray.content == "Dạ x ạ"


def test_arguments_follow_tool_schema_types() -> None:
    text = (
        "<tool_call>search_products\n<arg_key>query</arg_key><arg_value>65</arg_value>\n"
        "<arg_key>max_price</arg_key><arg_value>500000</arg_value>\n</tool_call>"
    )
    call = recover_text_tool_calls(AIMessage(content=text), TOOLS_BY_NAME).tool_calls[0]
    assert call["args"] == {"query": "65", "max_price": 500000}
    TOOLS_BY_NAME["search_products"].args_schema.model_validate(call["args"])


async def test_graph_executes_recovered_call_instead_of_showing_markup() -> None:
    seen: list[dict[str, Any]] = []

    @tool
    async def verify_payment_receipt(order_code: str, image_ref: str, phone: str) -> dict:
        """Đối soát biên lai."""
        seen.append({"order_code": order_code, "image_ref": image_ref, "phone": phone})
        return {"ok": True, "order_code": order_code, "risk_status": "review_required"}

    llm = GenericFakeChatModel(
        messages=iter(
            [
                AIMessage(content=LEAKED),
                AIMessage(content="Dạ em đã gửi biên lai sang chủ shop đối chiếu ạ."),
            ]
        )
    )
    graph = build_graph(
        llm=llm, tools_by_name={"verify_payment_receipt": verify_payment_receipt}
    )
    result = await graph.ainvoke(
        {"messages": [HumanMessage(content="bill đơn DH-0009")], "turn_id": "t",
         "guard_retries": 0},
        config={"configurable": {"thread_id": "glm-leak"}},
    )
    assert seen == [
        {"order_code": "DH-0009", "image_ref": "img_47c3683e5313419dbe22a244",
         "phone": "0839070805"}
    ]
    final = result["messages"][-1].content
    assert "<arg_key>" not in final and "</tool_call>" not in final


async def test_stream_never_sends_unknown_tool_markup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "llm_mode", "mock")
    llm = GenericFakeChatModel(messages=iter([AIMessage(content=UNKNOWN_BLOCK)]))
    graph = build_graph(llm=llm, vision_llm=llm, tools_by_name=dict(ALLOWED))

    async def _no_save(**_: Any) -> None:
        return None

    monkeypatch.setattr("app.api.chat.get_graph", lambda: graph)
    monkeypatch.setattr("app.api.chat.save_chat_turn", _no_save)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/chat/stream",
            json={"session_id": "s-unknown-tool", "message": "",
                  "image_ref": "sample:desk_setup_sample.png"},
        )
    assert resp.status_code == 200
    message_frame = resp.text.split("event: message", 1)[1]
    assert "Dạ em xem ảnh rồi ạ." in message_frame
    for marker in ("tool_call", "arg_key", "arg_value", "drop_tables"):
        assert marker not in message_frame


def test_nullable_string_arg_null_becomes_none_and_orphaned_tool_calls_cleaned() -> None:
    from app.agent.graph import _prepare_prompt_messages

    text = (
        "<tool_call>request_owner_approval\n"
        "<arg_key>kind</arg_key><arg_value>b2b_discount</arg_value>\n"
        "<arg_key>summary</arg_key><arg_value>Xin giảm 15%</arg_value>\n"
        "<arg_key>order_code</arg_key><arg_value>null</arg_value>\n"
        "</tool_call>"
    )
    call = recover_text_tool_calls(AIMessage(content=text), TOOLS_BY_NAME).tool_calls[0]
    assert call["args"]["order_code"] is None

    orphaned = AIMessage(
        content="",
        tool_calls=[{"name": "search_products", "args": {"query": "hub"}, "id": "call-orphan"}],
    )
    prepared, _ = _prepare_prompt_messages([HumanMessage(content="tìm hub"), orphaned])
    assert len(prepared) == 2
    assert isinstance(prepared[1], AIMessage)
    assert not prepared[1].tool_calls
    assert prepared[1].content

