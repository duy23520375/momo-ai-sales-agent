import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4
from weakref import WeakValueDictionary

from fastapi import APIRouter
from langchain_core.messages import HumanMessage
from sse_starlette.sse import EventSourceResponse

from app.agent.graph import get_graph
from app.agent.llm import _extract_text
from app.schemas import ChatRequest

router = APIRouter(prefix="/api/chat", tags=["chat"])
_SESSION_LOCKS: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


def _get_session_lock(session_id: str) -> asyncio.Lock:
    lock = _SESSION_LOCKS.get(session_id)
    if lock is None:
        lock = asyncio.Lock()
        _SESSION_LOCKS[session_id] = lock
    return lock


def _sse(event: str, payload: dict[str, Any]) -> dict[str, str]:
    return {"event": event, "data": json.dumps(payload, ensure_ascii=False)}


def _summarize_tool_output(name: str, ok: bool, output: dict[str, Any]) -> str:
    if not ok:
        return str(output.get("error") or output.get("message") or "Thất bại")
    if name == "save_customer_profile" and isinstance(output.get("customer"), dict):
        cust_name = str(output["customer"].get("name") or "Khách hàng")
        if output.get("returning"):
            return f"Khách quen: {cust_name}"
        return f"Đã lưu hồ sơ: {cust_name}"
    if name == "verify_and_lookup_order" and output.get("order_code"):
        return f"Xác thực đơn {output['order_code']}"
    if name == "upsert_support_ticket" and output.get("code"):
        verb = "Gộp phiếu" if output.get("action") == "updated" else "Tạo phiếu"
        return f"{verb} {output['code']}"
    if name == "create_order_with_qr" and output.get("order_code"):
        code = str(output["order_code"])
        if output.get("total") is not None:
            total_fmt = f"{int(output['total']):,}₫".replace(",", ".")
            return f"Đơn {code} · {total_fmt}"
        return f"Đơn {code}"
    if name == "request_owner_approval" and output.get("code"):
        verb = "Cập nhật duyệt" if output.get("action") == "updated" else "Chờ duyệt"
        return f"{verb} {output['code']}"
    if "items" in output and isinstance(output["items"], list):
        return f"Tìm thấy {len(output['items'])} kết quả"
    if output.get("total") is not None:
        return f"Tổng {int(output['total']):,}₫".replace(",", ".")
    return "Hoàn tất"


@router.post("/stream")
async def stream_chat(req: ChatRequest) -> EventSourceResponse:
    turn_id = uuid4().hex

    async def event_generator() -> AsyncIterator[dict[str, str]]:
        # Serialize concurrent requests for the same session_id to prevent race conditions
        # (e.g. duplicate "OK chốt" submissions reading the same unconsumed quote snapshot).
        session_lock = _get_session_lock(req.session_id)
        async with session_lock:
            yield _sse("session", {"session_id": req.session_id, "turn_id": turn_id})

            graph = get_graph()
            turn_input = {
                "messages": [HumanMessage(content=req.message)],
                "turn_id": turn_id,
                "guard_retries": 0,
            }
            config = {"configurable": {"thread_id": req.session_id}, "recursion_limit": 25}

            turn_artifacts: list[dict[str, Any]] = []
            final_text = ""

            try:
                async for chunk in graph.astream(turn_input, config=config, stream_mode="updates"):
                    if "agent" in chunk:
                        msgs = chunk["agent"].get("messages") or []
                        if msgs:
                            last_msg = msgs[-1]
                            tool_calls = getattr(last_msg, "tool_calls", None) or []
                            if tool_calls:
                                for tc in tool_calls:
                                    yield _sse(
                                        "tool_start",
                                        {"name": tc.get("name", ""), "args": tc.get("args", {})},
                                    )
                            else:
                                final_text = _extract_text(last_msg.content)

                    if "tools" in chunk:
                        for rec in chunk["tools"].get("tool_records", []):
                            name = str(rec.get("name", ""))
                            ok = bool(rec.get("ok", False))
                            output = (
                                rec.get("output") if isinstance(rec.get("output"), dict) else {}
                            )
                            yield _sse(
                                "tool_end",
                                {
                                    "name": name,
                                    "ok": ok,
                                    "summary": _summarize_tool_output(name, ok, output),
                                },
                            )
                            artifact = output.get("artifact")
                            if (
                                ok
                                and isinstance(artifact, dict)
                                and not output.get("already_created")
                            ):
                                turn_artifacts.append(artifact)

                    if "guardrail" in chunk:
                        guard_update = chunk["guardrail"]
                        gr = guard_update.get("guard_result", {})
                        if gr.get("final", True):
                            msgs = guard_update.get("messages") or []
                            if msgs:
                                final_text = _extract_text(msgs[-1].content)
                            yield _sse(
                                "guardrail",
                                {
                                    "passed": bool(gr.get("passed", True)),
                                    "violations": list(gr.get("violations", [])),
                                    "retried": bool(gr.get("retried", False)),
                                },
                            )
                            yield _sse(
                                "message",
                                {
                                    "text": final_text,
                                    "artifacts": turn_artifacts,
                                },
                            )
                yield _sse("done", {})
            except Exception as exc:
                yield _sse("error", {"message": str(exc)})
                yield _sse("done", {})

    return EventSourceResponse(event_generator())
