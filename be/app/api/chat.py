import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from typing import Annotated, Any
from uuid import uuid4
from weakref import WeakValueDictionary

from fastapi import APIRouter, Depends, Header, HTTPException
from langchain_core.messages import HumanMessage
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.agent.graph import get_graph
from app.agent.llm import _extract_text
from app.config import settings
from app.db import get_session
from app.schemas import ChatRequest, ChatSessionHistoryResponse
from app.services.account_store import get_session_account_owner
from app.services.account_store import logged_in_claims as resolve_logged_in_claims
from app.services.demo_protection import limit_chat_session
from app.services.session_store import load_session_history, save_chat_turn
from app.services.upload_store import resolve_image_ref
from app.services.vietqr import checkout_payment_message

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/chat", tags=["chat"])
_SESSION_LOCKS: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


def _get_session_lock(session_id: str) -> asyncio.Lock:
    lock = _SESSION_LOCKS.get(session_id)
    if lock is None:
        lock = asyncio.Lock()
        _SESSION_LOCKS[session_id] = lock
    return lock


def _interrupted_turn_recovery_text(
    completed_tools: list[dict[str, Any]],
    final_artifacts: list[dict[str, Any]],
) -> str:
    order_art = next(
        (
            a
            for a in final_artifacts
            if isinstance(a, dict) and a.get("type") == "order" and a.get("order_code")
        ),
        None,
    )
    if order_art is not None:
        order_code = str(order_art["order_code"])
        qr_art = next(
            (
                a
                for a in final_artifacts
                if isinstance(a, dict)
                and a.get("type") in {"qr", "vietqr"}
                and a.get("order_code") == order_code
            ),
            None,
        )
        return checkout_payment_message(
            order_code,
            _safe_int(order_art.get("total"), 0),
            available=bool((qr_art or {}).get("url")),
            is_demo=bool((qr_art or {}).get("is_demo")),
        )
    if completed_tools:
        return (
            "Dạ yêu cầu của anh/chị đã được hệ thống ghi nhận. "
            "Anh/chị tải lại trang hoặc nhắn tiếp để em hỗ trợ nhé."
        )
    return ""


def _log_background_persist_error(task: asyncio.Task[Any]) -> None:
    try:
        exc = task.exception()
    except BaseException:
        return
    if exc is not None:
        logger.warning("Failed to persist interrupted chat turn", exc_info=exc)


def _sse(event: str, payload: dict[str, Any]) -> dict[str, str]:
    return {"event": event, "data": json.dumps(payload, ensure_ascii=False)}


def _opt_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def _safe_int(value: Any, default: int = 0) -> int:
    parsed = _opt_int(value)
    return parsed if parsed is not None else default


def _safe_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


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
        total_val = _opt_int(output.get("total"))
        if total_val is not None:
            total_fmt = f"{total_val:,}₫".replace(",", ".")
            return f"Đơn {code} · {total_fmt}"
        return f"Đơn {code}"
    if name == "verify_payment_receipt" and output.get("order_code"):
        return f"Đối soát {output['order_code']}"
    if name == "request_owner_approval" and output.get("code"):
        verb = "Cập nhật duyệt" if output.get("action") == "updated" else "Chờ duyệt"
        return f"{verb} {output['code']}"
    if "items" in output and isinstance(output["items"], list):
        return f"Tìm thấy {len(output['items'])} kết quả"
    total_val = _opt_int(output.get("total"))
    if total_val is not None:
        return f"Tổng {total_val:,}₫".replace(",", ".")
    return "Hoàn tất"


def _extract_tool_artifacts(
    name: str,
    ok: bool,
    output: dict[str, Any],
) -> list[dict[str, Any]]:
    if not ok or output.get("already_created"):
        return []

    if name == "create_order_with_qr":
        out: list[dict[str, Any]] = []
        if output.get("order_code"):
            raw_installment = output.get("installment")
            installment_months = (
                _opt_int(raw_installment.get("months"))
                if isinstance(raw_installment, dict)
                else None
            )
            out.append(
                {
                    "type": "order",
                    "order_code": str(output["order_code"]),
                    "order_status": str(output.get("order_status") or "created"),
                    "payment_status": str(output.get("payment_status") or "pending"),
                    "payment_method": str(output.get("payment_method") or "vietqr"),
                    "installment_months": installment_months,
                    "subtotal": _opt_int(output.get("subtotal")),
                    "discount": _opt_int(output.get("discount")),
                    "total": _safe_int(output.get("total"), 0),
                    "items": _safe_list(output.get("items")),
                }
            )
        existing_qr = output.get("artifact")
        if isinstance(existing_qr, dict):
            out.append(existing_qr)
        return out

    existing = output.get("artifact")
    if isinstance(existing, dict):
        return [existing]

    if name == "verify_and_lookup_order" and isinstance(output.get("order"), dict):
        order = output["order"]
        return [
            {
                "type": "order",
                "order_code": str(order.get("order_code") or output.get("order_code") or ""),
                "order_status": str(order.get("order_status") or "created"),
                "payment_status": str(order.get("payment_status") or "pending"),
                "payment_method": str(order.get("payment_method") or "vietqr"),
                "installment_months": _opt_int(order.get("installment_months")),
                "subtotal": _opt_int(order.get("subtotal")),
                "discount": _opt_int(order.get("discount")),
                "total": _safe_int(order.get("total"), 0),
                "created_at": order.get("created_at"),
                "items_warranty": _safe_list(output.get("items_warranty")),
            }
        ]

    if name == "upsert_support_ticket" and isinstance(output.get("ticket"), dict):
        ticket = output["ticket"]
        comments = _safe_list(ticket.get("comments"))
        latest_comment: str | None = None
        if len(comments) > 1 and isinstance(comments[-1], dict):
            raw_latest = str(comments[-1].get("text") or "").strip()
            latest_comment = raw_latest or None
        parsed_cc = _opt_int(ticket.get("comment_count"))
        comment_count = parsed_cc if parsed_cc is not None else (len(comments) if comments else 1)
        return [
            {
                "type": "ticket",
                "action": str(output.get("action") or "created"),
                "code": str(ticket.get("code") or output.get("code") or ""),
                "order_code": ticket.get("order_code"),
                "status": str(ticket.get("status") or "open"),
                "priority": str(ticket.get("priority") or "normal"),
                "summary": str(ticket.get("summary") or ""),
                "comment_count": comment_count,
                "latest_comment": latest_comment,
            }
        ]

    if name == "verify_payment_receipt":
        out_artifacts: list[dict[str, Any]] = []
        order = output.get("order")
        if isinstance(order, dict) and (order.get("order_code") or output.get("order_code")):
            out_artifacts.append(
                {
                    "type": "order",
                    "order_code": str(order.get("order_code") or output.get("order_code") or ""),
                    "order_status": str(order.get("order_status") or "created"),
                    "payment_status": str(order.get("payment_status") or "pending"),
                    "payment_method": str(order.get("payment_method") or "vietqr"),
                    "installment_months": _opt_int(order.get("installment_months")),
                    "subtotal": _opt_int(order.get("subtotal")),
                    "discount": _opt_int(order.get("discount")),
                    "total": _safe_int(order.get("total"), 0),
                    "items": _safe_list(order.get("items")),
                }
            )
        approval = output.get("approval")
        if isinstance(approval, dict) and approval.get("code"):
            out_artifacts.append(
                {
                    "type": "approval",
                    "action": str(output.get("approval_action") or "created"),
                    "code": str(approval["code"]),
                    "approval_kind": str(approval.get("approval_kind") or "receipt_review"),
                    "order_code": approval.get("order_code"),
                    "status": str(approval.get("status") or "pending"),
                    "priority": str(approval.get("priority") or "high"),
                    "summary": str(approval.get("summary") or ""),
                    "requested_discount_pct": _opt_int(approval.get("requested_discount_pct")),
                }
            )
        return out_artifacts

    if name == "request_owner_approval" and isinstance(output.get("approval"), dict):
        approval = output["approval"]
        return [
            {
                "type": "approval",
                "action": str(output.get("action") or "created"),
                "code": str(approval.get("code") or output.get("code") or ""),
                "approval_kind": str(approval.get("approval_kind") or "b2b_discount"),
                "order_code": approval.get("order_code"),
                "status": str(approval.get("status") or "pending"),
                "priority": str(approval.get("priority") or "normal"),
                "summary": str(approval.get("summary") or ""),
                "requested_discount_pct": _opt_int(approval.get("requested_discount_pct")),
            }
        ]

    return []


def _artifact_dedup_key(artifact: dict[str, Any]) -> tuple[str, str] | None:
    art_type = str(artifact.get("type") or "")
    if art_type == "order" and artifact.get("order_code"):
        return ("order", str(artifact["order_code"]))
    if art_type in {"qr", "vietqr"} and artifact.get("order_code"):
        return ("qr", str(artifact["order_code"]))
    if art_type in {"ticket", "approval"} and artifact.get("code"):
        return (art_type, str(artifact["code"]))
    return None


def _dedup_turn_artifacts(artifacts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    has_non_empty_products = any(
        a.get("type") == "products" and bool(a.get("items")) for a in artifacts
    )
    if not has_non_empty_products:
        return artifacts
    return [a for a in artifacts if not (a.get("type") == "products" and not a.get("items"))]


@router.post("/stream", dependencies=[Depends(limit_chat_session)])
async def stream_chat(
    req: ChatRequest,
    authorization: Annotated[str | None, Header()] = None,
) -> EventSourceResponse:
    turn_id = uuid4().hex
    # Khách đã đăng nhập: Agent nhận hồ sơ qua config; token sai/hết hạn → chat như khách vãng lai.
    (logged_in_customer_id, logged_in_pwd_tag), (owner_id, owner_has_password) = (
        await asyncio.gather(
            resolve_logged_in_claims(authorization),
            get_session_account_owner(req.session_id),
        )
    )
    if owner_has_password and owner_id is not None and logged_in_customer_id != owner_id:
        raise HTTPException(
            status_code=403,
            detail="Phiên trò chuyện này thuộc về tài khoản khác, vui lòng mở phiên mới.",
        )
    clean_image_ref = (req.image_ref or "").strip() or None
    if (
        clean_image_ref is not None
        and clean_image_ref.startswith("sample:bill_")
        and settings.llm_mode_effective == "live"
        and not settings.allow_payment_simulation
    ):
        raise HTTPException(
            status_code=403,
            detail="Ảnh biên lai mẫu chỉ dùng trên môi trường demo giả lập.",
        )
    if clean_image_ref is not None and resolve_image_ref(clean_image_ref) is None:
        raise HTTPException(
            status_code=404,
            detail="Ảnh đính kèm không tồn tại hoặc đã hết hạn.",
        )

    user_display_text = req.message.strip() or "Nhờ shop xem giúp mình ảnh đính kèm này ạ."
    if clean_image_ref is not None:
        human_msg = HumanMessage(
            content=f"{user_display_text}\n[ĐÍNH KÈM ẢNH: image_ref={clean_image_ref}]",
            additional_kwargs={"image_ref": clean_image_ref},
        )
    else:
        human_msg = HumanMessage(content=req.message)

    async def event_generator() -> AsyncIterator[dict[str, str]]:
        # Serialize concurrent requests for the same session_id to prevent race conditions
        # (e.g. duplicate "OK chốt" submissions reading the same unconsumed quote snapshot).
        session_lock = _get_session_lock(req.session_id)
        async with session_lock:
            yield _sse("session", {"session_id": req.session_id, "turn_id": turn_id})

            graph = get_graph()
            turn_input = {
                "messages": [human_msg],
                "turn_id": turn_id,
                "guard_retries": 0,
            }
            config = {
                "configurable": {
                    "thread_id": req.session_id,
                    "customer_id": logged_in_customer_id,
                    "password_tag": logged_in_pwd_tag,
                },
                "recursion_limit": 25,
            }

            turn_started = time.perf_counter()
            pending_tools: list[dict[str, Any]] = []
            completed_tools: list[dict[str, Any]] = []
            guardrail_payload: dict[str, Any] | None = None
            customer_id: int | None = logged_in_customer_id
            turn_artifacts: list[dict[str, Any]] = []
            final_text = ""
            turn_persisted = False

            try:
                async for chunk in graph.astream(turn_input, config=config, stream_mode="updates"):
                    if "agent" in chunk:
                        msgs = chunk["agent"].get("messages") or []
                        if msgs:
                            last_msg = msgs[-1]
                            tool_calls = getattr(last_msg, "tool_calls", None) or []
                            if tool_calls:
                                for tc in tool_calls:
                                    tc_name = str(tc.get("name", ""))
                                    tc_args = (
                                        tc.get("args", {})
                                        if isinstance(tc.get("args"), dict)
                                        else {}
                                    )
                                    pending_tools.append(
                                        {
                                            "name": tc_name,
                                            "args": tc_args,
                                            "started_at": time.perf_counter(),
                                        }
                                    )
                                    yield _sse("tool_start", {"name": tc_name, "args": tc_args})
                            else:
                                final_text = _extract_text(last_msg.content)

                    if "tools" in chunk:
                        for rec in chunk["tools"].get("tool_records", []):
                            name = str(rec.get("name", ""))
                            ok = bool(rec.get("ok", False))
                            output = (
                                rec.get("output") if isinstance(rec.get("output"), dict) else {}
                            )
                            summary = _summarize_tool_output(name, ok, output)
                            yield _sse(
                                "tool_end",
                                {
                                    "name": name,
                                    "ok": ok,
                                    "summary": summary,
                                },
                            )
                            match_idx = next(
                                (i for i, item in enumerate(pending_tools) if item["name"] == name),
                                None,
                            )
                            pending = pending_tools.pop(match_idx) if match_idx is not None else {}
                            elapsed_ms = (
                                (time.perf_counter() - float(pending["started_at"])) * 1000
                                if "started_at" in pending
                                else 0.0
                            )
                            duration_ms = max(0, round(elapsed_ms))
                            completed_tools.append(
                                {
                                    "name": name,
                                    "args": pending.get("args", {}),
                                    "ok": ok,
                                    "summary": summary,
                                    "duration_ms": duration_ms,
                                }
                            )
                            # Chỉ gắn phiên ẩn danh vào hồ sơ khách MỚI vừa tạo (không gắn vào
                            # khách cũ để tránh chiếm quyền gắn phiên chỉ bằng SĐT).
                            if (
                                ok
                                and logged_in_customer_id is None
                                and output.get("returning") is False
                                and isinstance(output.get("customer"), dict)
                            ):
                                raw_cid = output["customer"].get("id")
                                if isinstance(raw_cid, int) and not isinstance(raw_cid, bool):
                                    customer_id = raw_cid
                            for artifact in _extract_tool_artifacts(name, ok, output):
                                dedup_key = _artifact_dedup_key(artifact)
                                if dedup_key is not None:
                                    turn_artifacts = [
                                        a
                                        for a in turn_artifacts
                                        if _artifact_dedup_key(a) != dedup_key
                                    ]
                                turn_artifacts.append(artifact)

                    if "guardrail" in chunk:
                        guard_update = chunk["guardrail"]
                        gr = guard_update.get("guard_result", {})
                        if gr.get("final", True):
                            msgs = guard_update.get("messages") or []
                            if msgs:
                                final_text = _extract_text(msgs[-1].content)
                            guardrail_payload = {
                                "passed": bool(gr.get("passed", True)),
                                "violations": list(gr.get("violations", [])),
                                "retried": bool(gr.get("retried", False)),
                            }
                            artifacts_out = _dedup_turn_artifacts(turn_artifacts)
                            yield _sse("guardrail", guardrail_payload)
                            yield _sse(
                                "message",
                                {
                                    "text": final_text,
                                    "artifacts": artifacts_out,
                                },
                            )
                final_artifacts = _dedup_turn_artifacts(turn_artifacts)
                if final_text or final_artifacts or guardrail_payload is not None:
                    latency_ms = max(0, round((time.perf_counter() - turn_started) * 1000))
                    turn_persisted = True
                    try:
                        await save_chat_turn(
                            session_id=req.session_id,
                            turn_id=turn_id,
                            user_text=user_display_text,
                            assistant_text=final_text,
                            latency_ms=latency_ms,
                            tool_calls=completed_tools,
                            guardrail=guardrail_payload,
                            artifacts=final_artifacts,
                            user_image_ref=clean_image_ref,
                            customer_id=customer_id,
                        )
                    except Exception:
                        logger.warning(
                            "Failed to persist chat turn for session %s",
                            req.session_id,
                            exc_info=True,
                        )
                yield _sse("done", {})
            except Exception:
                logger.exception(
                    "Unhandled error during chat stream for session %s",
                    req.session_id,
                )
                final_artifacts = _dedup_turn_artifacts(turn_artifacts)
                has_created_order = any(
                    isinstance(a, dict) and a.get("type") == "order" and a.get("order_code")
                    for a in final_artifacts
                )
                if not turn_persisted and has_created_order:
                    recovery_text = _interrupted_turn_recovery_text(
                        completed_tools, final_artifacts
                    )
                    latency_ms = max(0, round((time.perf_counter() - turn_started) * 1000))
                    turn_persisted = True
                    try:
                        await save_chat_turn(
                            session_id=req.session_id,
                            turn_id=turn_id,
                            user_text=user_display_text,
                            assistant_text=recovery_text,
                            latency_ms=latency_ms,
                            tool_calls=completed_tools,
                            guardrail=guardrail_payload,
                            artifacts=final_artifacts,
                            user_image_ref=clean_image_ref,
                            customer_id=customer_id,
                        )
                    except Exception:
                        logger.warning(
                            "Failed to persist interrupted order turn for session %s",
                            req.session_id,
                            exc_info=True,
                        )
                    yield _sse(
                        "guardrail",
                        guardrail_payload
                        or {"passed": True, "violations": [], "retried": False},
                    )
                    yield _sse(
                        "message",
                        {"text": recovery_text, "artifacts": final_artifacts},
                    )
                    yield _sse("done", {})
                    return
                yield _sse(
                    "error",
                    {
                        "message": (
                            "Hệ thống đang tạm gián đoạn khi xử lý yêu cầu. "
                            "Anh/chị vui lòng bấm Thử lại sau giây lát ạ."
                        )
                    },
                )
                yield _sse("done", {})
            finally:
                if not turn_persisted and (completed_tools or turn_artifacts or final_text):
                    final_artifacts = _dedup_turn_artifacts(turn_artifacts)
                    recovery_text = final_text or _interrupted_turn_recovery_text(
                        completed_tools, final_artifacts
                    )
                    if recovery_text or final_artifacts:
                        latency_ms = max(0, round((time.perf_counter() - turn_started) * 1000))
                        turn_persisted = True
                        save_task = asyncio.create_task(
                            save_chat_turn(
                                session_id=req.session_id,
                                turn_id=turn_id,
                                user_text=user_display_text,
                                assistant_text=recovery_text,
                                latency_ms=latency_ms,
                                tool_calls=completed_tools,
                                guardrail=guardrail_payload,
                                artifacts=final_artifacts,
                                user_image_ref=clean_image_ref,
                                customer_id=customer_id,
                            )
                        )
                        save_task.add_done_callback(_log_background_persist_error)
                        try:
                            await asyncio.shield(save_task)
                        except BaseException:
                            pass

    return EventSourceResponse(event_generator())


@router.get("/sessions/{session_id}", response_model=ChatSessionHistoryResponse)
async def get_chat_session(
    session_id: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> ChatSessionHistoryResponse:
    clean_id = session_id.strip()
    if not clean_id or len(clean_id) > 128:
        raise HTTPException(status_code=422, detail="session_id không hợp lệ.")
    owner_id, owner_has_password = await get_session_account_owner(clean_id, session=session)
    if owner_has_password and owner_id is not None:
        logged_in_customer_id, _ = await resolve_logged_in_claims(authorization)
        if logged_in_customer_id != owner_id:
            raise HTTPException(
                status_code=403,
                detail="Phiên trò chuyện này thuộc về tài khoản khác.",
            )
    payload = await load_session_history(session, clean_id)
    return ChatSessionHistoryResponse(**payload)
