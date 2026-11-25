import json
import logging
import re
from functools import lru_cache
from typing import Any
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.agent.llm import _extract_text, get_llm, get_vision_llm, has_image_content
from app.agent.prompts import build_system_prompt
from app.agent.state import AgentState
from app.agent.tools import ALL_TOOLS, TOOLS_BY_NAME
from app.guardrails.checks import CODE_RE, ToolRecord, run_guardrails
from app.services.customer_core import normalize_vn_phone
from app.services.order_core import (
    CONFIRMATION_REQUIRED_RESULT,
    aggregate_order_items,
    normalize_payment_method,
)
from app.services.upload_store import load_image_data_url

logger = logging.getLogger(__name__)

MAX_TOOL_CALLS_PER_TURN = 6
_GUARDRAIL_FALLBACK_TEXT = (
    "Dạ em xin phép kiểm tra lại thông tin chính xác rồi phản hồi anh/chị ngay ạ."
)


def _is_real_human_message(msg: Any) -> bool:
    return isinstance(msg, HumanMessage) and not _extract_text(msg.content).startswith("[HỆ THỐNG")


def _is_delivered_assistant_reply(messages: list[Any], idx: int) -> bool:
    if idx < 0 or idx + 1 >= len(messages):
        return False
    msg = messages[idx]
    next_msg = messages[idx + 1]
    if not isinstance(msg, AIMessage) or getattr(msg, "tool_calls", None):
        return False
    text = _extract_text(msg.content).strip()
    return bool(text) and text != _GUARDRAIL_FALLBACK_TEXT and _is_real_human_message(next_msg)


def _reply_contains_phone(reply_text: str, clean_phone: str) -> bool:
    compact = re.sub(r"[\s.\-()]", "", reply_text)
    return clean_phone in compact or f"84{clean_phone[1:]}" in compact


def _coerce_item_dict(raw_item: Any) -> dict[str, Any]:
    item = raw_item.model_dump() if hasattr(raw_item, "model_dump") else dict(raw_item)
    qty = item.get("qty")
    if isinstance(qty, str) and qty.strip().isdigit():
        item["qty"] = int(qty.strip())
    return item


def _has_confirmed_prior_quote(
    state: AgentState,
    turn_id: str,
    order_args: dict[str, Any],
) -> bool:
    """Enforce strict two-step confirmation at the Graph level:
    1. An unconsumed `calculate_quote` (ok=True) from an earlier turn_id must exist with NO
       successful `create_order_with_qr` after it (prevents Turn-2 quote+order chaining AND
       cross-turn duplicate orders).
    2. The exact turn that produced that quote must have delivered a real (non-rejected,
       non-fallback) assistant text reply before the next user message.
    3. If `phone` is supplied, a delivered assistant summary at/after the quote turn (and
       before the current user turn) must contain the customer's normalized phone number so
       the user actually saw their contact/order summary before confirming.
    4. The requested items (SKU & aggregated qty) — and installment_months when paying by
       installment — must match that prior quote.
    """
    messages = state.get("messages", [])
    last_user_idx = -1
    for idx in range(len(messages) - 1, -1, -1):
        if _is_real_human_message(messages[idx]):
            last_user_idx = idx
            break
    if last_user_idx <= 0:
        return False

    # Find the latest unconsumed successful calculate_quote from an earlier turn.
    prior_quote_output: dict[str, Any] | None = None
    prior_quote_call_id: str | None = None
    for rec in reversed(state.get("tool_records", [])):
        rec_turn = rec.get("turn_id")
        if rec_turn == turn_id:
            continue
        if rec.get("name") == "create_order_with_qr" and rec.get("ok") is True:
            # All earlier quotes have already been consumed by a created order.
            return False
        if (
            rec.get("name") == "calculate_quote"
            and rec.get("ok") is True
            and isinstance(rec.get("output"), dict)
            and rec["output"].get("lines")
        ):
            prior_quote_output = rec["output"]
            raw_call_id = rec.get("tool_call_id")
            prior_quote_call_id = str(raw_call_id) if raw_call_id else None
            break

    if prior_quote_output is None:
        return False

    # Locate the exact ToolMessage for that quote so we verify THAT quote's turn delivered
    # a non-fallback reply (a later FAQ turn cannot rescue a quote turn that hit fallback).
    quote_msg_idx = -1
    if prior_quote_call_id is not None:
        for idx in range(last_user_idx - 1, -1, -1):
            msg = messages[idx]
            if (
                isinstance(msg, ToolMessage)
                and getattr(msg, "tool_call_id", None) == prior_quote_call_id
            ):
                quote_msg_idx = idx
                break
    if quote_msg_idx < 0:
        for idx in range(last_user_idx - 1, -1, -1):
            msg = messages[idx]
            if isinstance(msg, ToolMessage) and getattr(msg, "name", None) == "calculate_quote":
                quote_msg_idx = idx
                break

    next_human_after_quote = -1
    for idx in range(quote_msg_idx + 1, last_user_idx + 1):
        if _is_real_human_message(messages[idx]):
            next_human_after_quote = idx
            break
    if next_human_after_quote <= 0:
        return False

    quote_turn_reply_idx = next_human_after_quote - 1
    if not _is_delivered_assistant_reply(messages, quote_turn_reply_idx):
        return False

    # If a valid phone number is being submitted, verify that the customer actually saw
    # a delivered summary referencing that phone before the current confirmation turn.
    raw_phone = order_args.get("phone")
    if isinstance(raw_phone, str) and raw_phone.strip():
        clean_phone = normalize_vn_phone(raw_phone)
        if clean_phone is not None:
            phone_confirmed_in_summary = any(
                _reply_contains_phone(_extract_text(messages[idx].content), clean_phone)
                for idx in range(quote_turn_reply_idx, last_user_idx)
                if _is_delivered_assistant_reply(messages, idx)
            )
            if not phone_confirmed_in_summary:
                return False

    raw_items = order_args.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        return False
    try:
        req_normalized = aggregate_order_items([_coerce_item_dict(item) for item in raw_items])
        quote_normalized = aggregate_order_items(prior_quote_output["lines"])
    except (TypeError, ValueError):
        return False

    req_map = {it["sku"]: it["qty"] for it in req_normalized}
    quote_map = {it["sku"]: it["qty"] for it in quote_normalized}
    if req_map != quote_map:
        return False

    raw_method = order_args.get("payment_method")
    normalized_method = normalize_payment_method(
        raw_method if isinstance(raw_method, str) and raw_method.strip() else "vietqr"
    )
    if normalized_method == "installment":
        prior_installment = prior_quote_output.get("installment")
        req_months = order_args.get("installment_months")
        if (
            not isinstance(prior_installment, dict)
            or isinstance(req_months, bool)
            or not isinstance(req_months, int)
            or prior_installment.get("months") != req_months
        ):
            return False

    return True


def _has_inline_image_block(content: Any) -> bool:
    if not isinstance(content, list):
        return False
    return any(
        isinstance(item, dict) and item.get("type") in {"image_url", "image", "media"}
        for item in content
    )


def _prepare_prompt_messages(messages: list[Any]) -> tuple[list[Any], bool]:
    """Hydrate ảnh base64 cho lượt hiện tại và bỏ base64 ở các lượt cũ."""
    last_real_human_idx = -1
    for idx in range(len(messages) - 1, -1, -1):
        if _is_real_human_message(messages[idx]):
            last_real_human_idx = idx
            break

    prepared: list[Any] = []
    use_vision = False

    for idx, msg in enumerate(messages):
        if isinstance(msg, HumanMessage) and idx != last_real_human_idx:
            if _has_inline_image_block(msg.content):
                prepared.append(HumanMessage(content=_extract_text(msg.content)))
            else:
                prepared.append(msg)
            continue

        if idx == last_real_human_idx and isinstance(msg, HumanMessage):
            if _has_inline_image_block(msg.content):
                use_vision = True
                prepared.append(msg)
                continue

            extra = getattr(msg, "additional_kwargs", None) or {}
            raw_ref = str(extra.get("image_ref") or "").strip()
            if raw_ref:
                loaded = load_image_data_url(raw_ref)
                if loaded is not None:
                    _, data_url = loaded
                    use_vision = True
                    prepared.append(
                        HumanMessage(
                            content=[
                                {"type": "text", "text": _extract_text(msg.content)},
                                {"type": "image_url", "image_url": {"url": data_url}},
                            ],
                            additional_kwargs=dict(extra),
                        )
                    )
                    continue
            if has_image_content(msg):
                use_vision = True

        prepared.append(msg)

    return prepared, use_vision


def build_graph(
    llm: Any | None = None,
    tools_by_name: dict[str, Any] | None = None,
    checkpointer: Any | None = None,
    vision_llm: Any | None = None,
    graceful_live_error: bool = False,
) -> Any:
    active_tools = tools_by_name if tools_by_name is not None else TOOLS_BY_NAME
    active_llm = llm if llm is not None else get_llm(list(active_tools.values()))
    active_vision_llm = (
        vision_llm
        if vision_llm is not None
        else (llm if llm is not None else get_vision_llm(list(active_tools.values())))
    )
    active_checkpointer = checkpointer if checkpointer is not None else MemorySaver()

    async def agent_node(state: AgentState) -> dict[str, Any]:
        turn_id = state["turn_id"]
        turn_tool_count = sum(
            1 for rec in state.get("tool_records", []) if rec.get("turn_id") == turn_id
        )
        prepared_history, use_vision = _prepare_prompt_messages(state["messages"])
        prompt_messages = [SystemMessage(content=build_system_prompt()), *prepared_history]
        if turn_tool_count >= MAX_TOOL_CALLS_PER_TURN:
            prompt_messages.append(
                HumanMessage(
                    content=(
                        "[HỆ THỐNG] Đã đạt giới hạn số lần gọi tool trong lượt này. "
                        "Hãy trả lời tổng hợp dựa trên thông tin đã có."
                    )
                )
            )
        selected_llm = active_vision_llm if use_vision else active_llm
        try:
            response = await selected_llm.ainvoke(prompt_messages)
        except Exception:
            if graceful_live_error:
                logger.warning(
                    "LLM invocation failed in live mode; returning graceful error message.",
                    exc_info=True,
                )
                return {
                    "messages": [
                        AIMessage(
                            content=(
                                "Dạ hiện kết nối phân tích dữ liệu đang quá tải tạm thời, "
                                "anh/chị vui lòng thử gửi lại sau ít giây hoặc mô tả ngắn "
                                "nội dung ảnh để em hỗ trợ ngay ạ."
                            )
                        )
                    ]
                }
            raise
        if turn_tool_count >= MAX_TOOL_CALLS_PER_TURN and getattr(response, "tool_calls", None):
            response = AIMessage(content=_extract_text(response.content) or "Dạ em đã ghi nhận.")
        return {"messages": [response]}

    async def tools_node(state: AgentState) -> dict[str, Any]:
        last_msg = state["messages"][-1]
        turn_id = state["turn_id"]
        tool_calls = getattr(last_msg, "tool_calls", None) or []
        tool_messages: list[ToolMessage] = []
        new_records: list[dict[str, Any]] = []

        # Prevent duplicate order creation within the same turn (multi-tool calls or retries).
        existing_turn_order = next(
            (
                rec["output"]
                for rec in state.get("tool_records", [])
                if rec.get("turn_id") == turn_id
                and rec.get("name") == "create_order_with_qr"
                and rec.get("ok") is True
                and isinstance(rec.get("output"), dict)
            ),
            None,
        )

        for call in tool_calls:
            name = str(call.get("name", ""))
            raw_args = call.get("args")
            args = raw_args if isinstance(raw_args, dict) else {}
            call_id = str(call.get("id") or uuid4().hex)
            tool_fn = active_tools.get(name)
            if name == "create_order_with_qr" and existing_turn_order is not None:
                out = {**existing_turn_order, "already_created": True}
            elif name == "create_order_with_qr" and (
                args.get("confirmed_by_user") is not True
                or not _has_confirmed_prior_quote(state, turn_id, args)
            ):
                out = dict(CONFIRMATION_REQUIRED_RESULT)
            elif tool_fn is None:
                out = {"ok": False, "error": f"Unknown tool: {name}"}
            else:
                try:
                    raw_out = await tool_fn.ainvoke(args)
                    out = raw_out if isinstance(raw_out, dict) else {"ok": True, "data": raw_out}
                except Exception as exc:
                    out = {"ok": False, "error": str(exc)}
                if name == "create_order_with_qr" and bool(out.get("ok", False)):
                    existing_turn_order = out

            tool_messages.append(
                ToolMessage(
                    content=json.dumps(out, ensure_ascii=False),
                    tool_call_id=call_id,
                    name=name,
                )
            )
            new_records.append(
                {
                    "turn_id": turn_id,
                    "tool_call_id": call_id,
                    "name": name,
                    "ok": bool(out.get("ok", False)),
                    "output": out,
                }
            )

        return {"messages": tool_messages, "tool_records": new_records}

    async def guardrail_node(state: AgentState) -> dict[str, Any]:
        turn_id = state["turn_id"]
        retries = int(state.get("guard_retries", 0))
        all_records = state.get("tool_records", [])
        records = [
            ToolRecord(
                name=str(rec.get("name", "")),
                ok=bool(rec.get("ok", False)),
                output=rec.get("output") if isinstance(rec.get("output"), dict) else {},
            )
            for rec in all_records
            if rec.get("turn_id") == turn_id
        ]
        prior_catalog_records = [
            ToolRecord(
                name=str(rec.get("name", "")),
                ok=bool(rec.get("ok", False)),
                output=rec.get("output") if isinstance(rec.get("output"), dict) else {},
            )
            for rec in all_records
            if rec.get("turn_id") != turn_id
            and rec.get("name")
            in {
                "search_products",
                "calculate_quote",
                "create_order_with_qr",
                "verify_payment_receipt",
                "verify_and_lookup_order",
                "upsert_support_ticket",
                "request_owner_approval",
            }
        ]
        user_codes: set[str] = set()
        for msg in state["messages"]:
            if isinstance(msg, HumanMessage):
                msg_text = _extract_text(msg.content)
                if not msg_text.startswith("[HỆ THỐNG"):
                    user_codes.update(CODE_RE.findall(msg_text))
        reply_text = _extract_text(state["messages"][-1].content)
        violations = run_guardrails(
            reply_text,
            records,
            user_codes=user_codes,
            session_records=prior_catalog_records,
        )

        if not violations:
            return {
                "guard_result": {
                    "passed": True,
                    "violations": [],
                    "retried": retries > 0,
                    "final": True,
                }
            }

        violation_codes = [v.code for v in violations]
        if retries < 1:
            hints = " ".join(v.hint for v in violations)
            return {
                "messages": [HumanMessage(content=f"[HỆ THỐNG KIỂM DUYỆT] {hints}")],
                "guard_retries": retries + 1,
                "guard_result": {
                    "passed": False,
                    "violations": violation_codes,
                    "retried": False,
                    "final": False,
                },
            }

        fallback = AIMessage(content=_GUARDRAIL_FALLBACK_TEXT)
        return {
            "messages": [fallback],
            "guard_result": {
                "passed": False,
                "violations": violation_codes,
                "retried": True,
                "final": True,
            },
        }

    def route_after_agent(state: AgentState) -> str:
        last_msg = state["messages"][-1]
        if getattr(last_msg, "tool_calls", None):
            return "tools"
        return "guardrail"

    def route_after_guardrail(state: AgentState) -> str:
        if not state.get("guard_result", {}).get("final", True):
            return "agent"
        return END

    graph = StateGraph(AgentState)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", tools_node)
    graph.add_node("guardrail", guardrail_node)

    graph.add_edge(START, "agent")
    graph.add_conditional_edges(
        "agent", route_after_agent, {"tools": "tools", "guardrail": "guardrail"}
    )
    graph.add_edge("tools", "agent")
    graph.add_conditional_edges(
        "guardrail", route_after_guardrail, {"agent": "agent", END: END}
    )

    return graph.compile(checkpointer=active_checkpointer)


@lru_cache
def get_graph() -> Any:
    from app.agent.checkpoint import get_checkpointer

    return build_graph(
        llm=get_llm(ALL_TOOLS),
        tools_by_name=TOOLS_BY_NAME,
        checkpointer=get_checkpointer(),
        vision_llm=get_vision_llm(ALL_TOOLS),
        graceful_live_error=True,
    )
