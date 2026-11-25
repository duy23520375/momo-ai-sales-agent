import json
from functools import lru_cache
from typing import Any
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.agent.llm import _extract_text, get_llm
from app.agent.prompts import build_system_prompt
from app.agent.state import AgentState
from app.agent.tools import ALL_TOOLS, TOOLS_BY_NAME
from app.guardrails.checks import CODE_RE, ToolRecord, run_guardrails

MAX_TOOL_CALLS_PER_TURN = 6


def build_graph(
    llm: Any | None = None,
    tools_by_name: dict[str, Any] | None = None,
    checkpointer: Any | None = None,
) -> Any:
    active_tools = tools_by_name if tools_by_name is not None else TOOLS_BY_NAME
    active_llm = llm if llm is not None else get_llm(list(active_tools.values()))
    active_checkpointer = checkpointer if checkpointer is not None else MemorySaver()

    async def agent_node(state: AgentState) -> dict[str, Any]:
        turn_id = state["turn_id"]
        turn_tool_count = sum(
            1 for rec in state.get("tool_records", []) if rec.get("turn_id") == turn_id
        )
        prompt_messages = [SystemMessage(content=build_system_prompt()), *state["messages"]]
        if turn_tool_count >= MAX_TOOL_CALLS_PER_TURN:
            prompt_messages.append(
                HumanMessage(
                    content=(
                        "[HỆ THỐNG] Đã đạt giới hạn số lần gọi tool trong lượt này. "
                        "Hãy trả lời tổng hợp dựa trên thông tin đã có."
                    )
                )
            )
        response = await active_llm.ainvoke(prompt_messages)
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
            args = call.get("args") or {}
            call_id = str(call.get("id") or uuid4().hex)
            tool_fn = active_tools.get(name)
            if name == "create_order_with_qr" and existing_turn_order is not None:
                out = {**existing_turn_order, "already_created": True}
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
            and rec.get("name") in {"search_products", "calculate_quote", "create_order_with_qr"}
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

        fallback = AIMessage(
            content="Dạ em xin phép kiểm tra lại thông tin chính xác rồi phản hồi anh/chị ngay ạ."
        )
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
    return build_graph(llm=get_llm(ALL_TOOLS), tools_by_name=TOOLS_BY_NAME)
