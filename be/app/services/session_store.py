import logging
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import SessionLocal
from app.models import ChatMessage, ChatSession, Customer, Order, Ticket
from app.services.vietqr import (
    DEMO_TRANSFER_NOTICE,
    TRANSFER_UNAVAILABLE,
    checkout_payment_message,
    has_transfer_details,
    payment_qr_artifact,
    payment_setup_available,
)

logger = logging.getLogger(__name__)


def _normalize_tool_chips(
    raw_tools: Any,
    raw_tool_calls: Any,
) -> list[dict[str, Any]]:
    if isinstance(raw_tools, list) and raw_tools:
        return [
            {
                "name": str(item.get("name", "")),
                "status": str(item.get("status", "done")),
                "summary": item.get("summary"),
            }
            for item in raw_tools
            if isinstance(item, dict)
        ]
    if isinstance(raw_tool_calls, list):
        return [
            {
                "name": str(tc.get("name", "")),
                "status": "done" if tc.get("ok", True) else "error",
                "summary": tc.get("summary"),
            }
            for tc in raw_tool_calls
            if isinstance(tc, dict)
        ]
    return []


def build_assistant_trace(
    *,
    turn_id: str,
    latency_ms: int,
    tool_calls: list[dict[str, Any]],
    guardrail: dict[str, Any] | None,
    artifacts: list[dict[str, Any]],
) -> dict[str, Any]:
    """Đóng gói metadata trace cho một lượt trả lời của Agent."""
    tools = [
        {
            "name": str(tc.get("name", "")),
            "status": "done" if tc.get("ok", True) else "error",
            "summary": tc.get("summary"),
        }
        for tc in tool_calls
    ]
    return {
        "turn_id": turn_id,
        "latency_ms": max(0, int(latency_ms)),
        "tool_calls": list(tool_calls),
        "tools": tools,
        "guardrail": guardrail,
        "artifacts": list(artifacts),
    }


def serialize_chat_message(msg: Any) -> dict[str, Any]:
    """Chuyển đổi bản ghi ChatMessage sang định dạng JSON trả về cho Frontend."""
    role = str(getattr(msg, "role", "assistant"))
    trace = dict(getattr(msg, "trace", None) or {})
    created_at_val = getattr(msg, "created_at", None)
    created_at = (
        created_at_val.isoformat()
        if created_at_val is not None
        else datetime.now(UTC).isoformat()
    )

    if role == "user":
        raw_image_ref = trace.get("image_ref")
        image_ref = (
            str(raw_image_ref).strip()
            if isinstance(raw_image_ref, str) and raw_image_ref.strip()
            else None
        )
        image_url = f"/api/uploads/{image_ref}" if image_ref else None
        tools: list[dict[str, Any]] = []
        guardrail: dict[str, Any] | None = None
        artifacts: list[dict[str, Any]] = []
        latency_ms: int | None = None
    else:
        image_ref = None
        image_url = None
        tools = _normalize_tool_chips(trace.get("tools"), trace.get("tool_calls"))
        raw_guard = trace.get("guardrail")
        guardrail = dict(raw_guard) if isinstance(raw_guard, dict) else None
        raw_artifacts = trace.get("artifacts")
        artifacts = list(raw_artifacts) if isinstance(raw_artifacts, list) else []
        raw_latency = trace.get("latency_ms")
        latency_ms = (
            int(raw_latency)
            if isinstance(raw_latency, int) and not isinstance(raw_latency, bool)
            else None
        )

    return {
        "id": f"msg-{getattr(msg, 'id', 0)}",
        "role": role,
        "text": str(getattr(msg, "content", "")),
        "image_ref": image_ref,
        "image_url": image_url,
        "tools": tools,
        "guardrail": guardrail,
        "artifacts": artifacts,
        "latency_ms": latency_ms,
        "created_at": created_at,
        "proactive": role == "assistant" and trace.get("proactive") is True,
    }


async def persist_chat_turn_in_session(
    session: AsyncSession,
    *,
    session_id: str,
    turn_id: str,
    user_text: str,
    assistant_text: str,
    latency_ms: int,
    tool_calls: list[dict[str, Any]],
    guardrail: dict[str, Any] | None,
    artifacts: list[dict[str, Any]],
    user_image_ref: str | None = None,
    stage: str | None = None,
    slots: dict[str, Any] | None = None,
    customer_id: int | None = None,
) -> None:
    """Upsert chat_sessions và lưu cặp message user/assistant + trace vào chat_messages."""
    clean_session_id = session_id.strip()
    trace = build_assistant_trace(
        turn_id=turn_id,
        latency_ms=latency_ms,
        tool_calls=tool_calls,
        guardrail=guardrail,
        artifacts=artifacts,
    )

    async with session.begin():
        valid_customer_id: int | None = None
        if customer_id is not None:
            valid_customer_id = (
                await session.execute(
                    select(Customer.id).where(Customer.id == customer_id).limit(1)
                )
            ).scalars().first()

        chat_session = (
            await session.execute(
                select(ChatSession).where(ChatSession.id == clean_session_id).limit(1)
            )
        ).scalars().first()

        if chat_session is None:
            chat_session = ChatSession(
                id=clean_session_id,
                customer_id=valid_customer_id,
                stage=stage or "consult",
                cart=[],
                slots=dict(slots or {}),
            )
            session.add(chat_session)
            await session.flush()
        else:
            if stage:
                chat_session.stage = stage
            if slots:
                chat_session.slots = {**dict(chat_session.slots or {}), **slots}
            if valid_customer_id is not None:
                if chat_session.customer_id is None:
                    chat_session.customer_id = valid_customer_id
                elif chat_session.customer_id != valid_customer_id:
                    existing_owner_pwd = (
                        await session.execute(
                            select(Customer.password_hash)
                            .where(Customer.id == chat_session.customer_id)
                            .limit(1)
                        )
                    ).scalars().first()
                    if not existing_owner_pwd:
                        chat_session.customer_id = valid_customer_id
            chat_session.updated_at = datetime.now(UTC)

        clean_image_ref = (user_image_ref or "").strip() or None
        user_trace: dict[str, Any] = {"turn_id": turn_id}
        if clean_image_ref is not None:
            user_trace["image_ref"] = clean_image_ref

        user_msg = ChatMessage(
            session_id=clean_session_id,
            role="user",
            content=user_text,
            trace=user_trace,
        )
        assistant_msg = ChatMessage(
            session_id=clean_session_id,
            role="assistant",
            content=assistant_text,
            trace=trace,
        )
        session.add(user_msg)
        session.add(assistant_msg)
        await session.flush()


async def save_chat_turn(
    *,
    session_id: str,
    turn_id: str,
    user_text: str,
    assistant_text: str,
    latency_ms: int,
    tool_calls: list[dict[str, Any]],
    guardrail: dict[str, Any] | None,
    artifacts: list[dict[str, Any]],
    user_image_ref: str | None = None,
    stage: str | None = None,
    slots: dict[str, Any] | None = None,
    customer_id: int | None = None,
) -> None:
    """Mở AsyncSession và lưu một lượt hội thoại hoàn chỉnh xuống PostgreSQL."""
    async with SessionLocal() as session:
        await persist_chat_turn_in_session(
            session,
            session_id=session_id,
            turn_id=turn_id,
            user_text=user_text,
            assistant_text=assistant_text,
            latency_ms=latency_ms,
            tool_calls=tool_calls,
            guardrail=guardrail,
            artifacts=artifacts,
            user_image_ref=user_image_ref,
            stage=stage,
            slots=slots,
            customer_id=customer_id,
        )


async def load_session_history(session: AsyncSession, session_id: str) -> dict[str, Any]:
    """Tải trạng thái phiên và toàn bộ lịch sử tin nhắn đã lưu theo thứ tự thời gian."""
    clean_id = session_id.strip()
    chat_session = (
        await session.execute(select(ChatSession).where(ChatSession.id == clean_id).limit(1))
    ).scalars().first()
    rows = list(
        (
            await session.execute(
                select(ChatMessage)
                .where(ChatMessage.session_id == clean_id)
                .order_by(ChatMessage.id.asc())
            )
        )
        .scalars()
        .all()
    )

    if chat_session is None and not rows:
        return {
            "session_id": clean_id,
            "exists": False,
            "stage": "consult",
            "slots": {},
            "messages": [],
        }

    messages = [serialize_chat_message(row) for row in rows]
    await _overlay_live_artifact_statuses(session, messages, session_id=clean_id)
    return {
        "session_id": clean_id,
        "exists": True,
        "stage": chat_session.stage if chat_session is not None else "consult",
        "slots": dict(chat_session.slots or {}) if chat_session is not None else {},
        "messages": messages,
    }


def _refresh_qr_amount(artifact: dict[str, Any], total: int) -> None:
    if artifact.get("amount") == total:
        return
    artifact["amount"] = total
    url = artifact.get("url")
    if not isinstance(url, str) or not url:
        return
    try:
        parts = urlsplit(url)
        query = [
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if key != "amount"
        ]
        query.insert(0, ("amount", str(total)))
        artifact["url"] = parts._replace(query=urlencode(query, quote_via=quote)).geturl()
    except ValueError:
        logger.warning("Invalid VietQR URL for order %s", artifact.get("order_code"))


def _order_payment_qr(
    order: Any, existing: dict[str, Any] | None
) -> dict[str, Any]:
    order_code = str(order.order_code)
    total = int(order.total)
    qr = (
        dict(existing) if existing and has_transfer_details(existing) and payment_setup_available()
        else payment_qr_artifact(total, order_code)
    )
    _refresh_qr_amount(qr, total)
    qr.update(
        order_status=order.order_status,
        payment_status=order.payment_status,
        allow_simulation=settings.allow_payment_simulation,
    )
    return qr


def _approval_payment_qr(
    order: Any, approval_code: str, existing: dict[str, Any] | None
) -> dict[str, Any]:
    return {**_order_payment_qr(order, existing), "approval_code": approval_code}


async def _overlay_live_artifact_statuses(
    session: AsyncSession,
    messages: list[dict[str, Any]],
    *,
    session_id: str | None = None,
) -> None:
    """Đồng bộ trạng thái và số tiền mới nhất lên các thẻ artifact khi F5."""
    order_codes: set[str] = set()
    ticket_codes: set[str] = set()
    verified_order_codes: set[str] = set()
    existing_qrs: dict[str, dict[str, Any]] = {}
    approvals: list[dict[str, Any]] = []
    for msg in messages:
        for art in msg.get("artifacts") or []:
            if not isinstance(art, dict):
                continue
            art_type = art.get("type")
            if art_type in {"order", "qr", "vietqr"} and art.get("order_code"):
                order_code = str(art["order_code"])
                order_codes.add(order_code)
                if art_type in {"qr", "vietqr"}:
                    existing_qrs[order_code] = art
                    verified_order_codes.add(order_code)
                elif isinstance(art.get("items_warranty"), list):
                    # Only the order lookup tool returns this field after checking the owner.
                    verified_order_codes.add(order_code)
            elif art_type in {"ticket", "approval"} and art.get("code"):
                ticket_codes.add(str(art["code"]))
                if art_type == "approval":
                    approvals.append(art)

    if not order_codes and not ticket_codes:
        return

    order_map: dict[str, Any] = {}
    ticket_map: dict[str, Any] = {}
    try:
        if ticket_codes:
            # Read the decision first so approval cannot expose the pre-approval total.
            ticket_rows = (
                await session.execute(
                    select(
                        Ticket.code, Ticket.status, Ticket.kind, Ticket.order_code, Ticket.payload,
                    ).where(Ticket.code.in_(sorted(ticket_codes)))
                )
            ).all()
            ticket_map = {str(row.code): row for row in ticket_rows}
            if session_id:
                for ticket in ticket_map.values():
                    if (
                        ticket.kind == "approval"
                        and ticket.order_code
                        and (ticket.payload or {}).get("chat_session_id") == session_id
                    ):
                        order_codes.add(str(ticket.order_code))
                        verified_order_codes.add(str(ticket.order_code))
        if order_codes:
            order_rows = (
                await session.execute(
                    select(
                        Order.order_code,
                        Order.order_status,
                        Order.payment_status,
                        Order.total,
                        Order.discount,
                        Order.payment_method,
                    ).where(Order.order_code.in_(sorted(order_codes)))
                )
            ).all()
            order_map = {str(row.order_code): row for row in order_rows}
    except Exception:
        logger.warning("Failed to overlay live artifact statuses", exc_info=True)
        return

    payable_approvals: dict[str, dict[str, Any]] = {}
    for approval in approvals:
        ticket = ticket_map.get(approval["code"])
        if not ticket or ticket.kind != "approval" or ticket.status != "approved":
            continue
        order_code = ticket.order_code
        if order_code not in verified_order_codes:
            continue
        order = order_map.get(order_code)
        if (
            (ticket.payload or {}).get("approval_kind", "b2b_discount") == "b2b_discount"
            and order is not None
            and order.payment_method in {"vietqr", "installment"}
            and order.payment_status == "pending"
            and order.order_status not in {"cancelled", "refund_approved"}
            and order.total > 0
        ):
            payable_approvals[order_code] = approval

    for msg in messages:
        if not msg.get("artifacts"):
            continue
        updated_arts: list[dict[str, Any]] = []
        for art in msg["artifacts"]:
            if not isinstance(art, dict):
                continue
            art_copy = dict(art)
            art_type = art_copy.get("type")
            order_code = art_copy.get("order_code")
            if art_type in {"order", "qr", "vietqr"} and order_code in order_map:
                order = order_map[order_code]
                art_copy["order_status"] = str(order.order_status)
                art_copy["payment_status"] = str(order.payment_status)
                if art_type == "order":
                    art_copy["total"] = int(order.total)
                    art_copy["discount"] = int(order.discount)
                else:
                    qr = _order_payment_qr(order, art_copy)
                    if (
                        order.payment_status == "pending"
                        and order.order_status not in {"cancelled", "refund_approved"}
                        and (not qr["url"] or not has_transfer_details(art_copy))
                        and any(
                            tool.get("name") == "create_order_with_qr"
                            and tool.get("status") == "done"
                            for tool in msg.get("tools") or []
                        )
                    ):
                        msg["text"] = checkout_payment_message(
                            order_code, int(order.total),
                            available=bool(qr["url"]), is_demo=bool(qr.get("is_demo")),
                        )
                    if order_code in payable_approvals:
                        continue
                    art_copy = qr
            elif art_type in {"ticket", "approval"} and art_copy.get("code") in ticket_map:
                ticket = ticket_map[art_copy["code"]]
                art_copy["status"] = str(ticket.status)
                if art_type == "approval" and ticket.kind == "approval":
                    t_payload = ticket.payload or {}
                    t_kind = str(t_payload.get("approval_kind") or "b2b_discount")
                    preserve_proactive_msg = bool(
                        msg.get("proactive") and art_copy.get("customer_message")
                    )
                    if ticket.status == "approved":
                        pct = t_payload.get("approved_discount_pct")
                        if type(pct) is int:
                            art_copy["approved_discount_pct"] = pct
                        if not preserve_proactive_msg:
                            if t_kind == "receipt_review":
                                art_copy["customer_message"] = (
                                    "Chủ shop đã xử lý phiếu rà soát khoản chuyển cần hoàn."
                                    if t_payload.get("excess_transfer")
                                    else "Chủ shop đã xử lý phiếu rà soát giao dịch."
                                )
                            elif t_kind == "refund_exception":
                                art_copy["customer_message"] = (
                                    "Chủ shop đã chấp thuận yêu cầu đổi trả/hoàn tiền."
                                )
                            else:
                                suffix = f" chiết khấu {pct}%" if type(pct) is int else " yêu cầu"
                                art_copy["customer_message"] = f"Chủ shop đã duyệt{suffix}."
                        if ticket.order_code in verified_order_codes:
                            art_copy["order_code"] = ticket.order_code
                        elif t_kind == "b2b_discount" and not ticket.order_code:
                            if not preserve_proactive_msg:
                                if t_payload.get("draft_items"):
                                    art_copy["customer_message"] += (
                                        " Bạn có thể yêu cầu báo giá mới rồi xác nhận "
                                        "để chốt đơn theo giá đã duyệt."
                                    )
                                else:
                                    art_copy["customer_message"] += (
                                        " Phiếu này chưa gắn với đơn hàng."
                                    )
                    elif ticket.status == "rejected" and not preserve_proactive_msg:
                        if t_kind == "receipt_review" and t_payload.get("excess_transfer"):
                            art_copy["customer_message"] = (
                                "Chủ shop chưa duyệt phiếu rà soát khoản chuyển cần hoàn."
                            )
                        elif t_kind == "receipt_review":
                            art_copy["customer_message"] = (
                                "Chủ shop chưa xác nhận được giao dịch này."
                            )
                        else:
                            art_copy["customer_message"] = "Chủ shop đã từ chối yêu cầu này."
                    if payable_approvals.get(ticket.order_code) is art:
                        order = order_map[ticket.order_code]
                        qr = _approval_payment_qr(
                            order, ticket.code, existing_qrs.get(ticket.order_code),
                        )
                        pct = (ticket.payload or {}).get("approved_discount_pct")
                        suffix = f" chiết khấu {pct}%" if type(pct) is int else " yêu cầu"
                        decision = f"Chủ shop đã duyệt{suffix}."
                        art_copy["customer_message"] = decision
                        is_demo = qr.get("is_demo") is True
                        if qr["url"] and not is_demo:
                            art_copy["customer_message"] = (
                                f"{decision} Bạn có thể thanh toán qua VietQR bên dưới."
                            )
                        if msg.get("proactive"):
                            total_fmt = f"{int(order.total):,}₫".replace(",", ".")
                            discount_fmt = f"{int(order.discount):,}₫".replace(",", ".")
                            lead = (
                                f"Dạ em báo tin vui: chủ shop đã duyệt{suffix} cho đơn "
                                f"{order.order_code} (phiếu {ticket.code}) ạ. "
                                f"Tổng thanh toán mới của đơn là {total_fmt} "
                                f"(đã giảm {discount_fmt})."
                            )
                            if is_demo:
                                msg["text"] = f"{lead} {DEMO_TRANSFER_NOTICE}"
                            elif not qr["url"]:
                                msg["text"] = f"{lead} {TRANSFER_UNAVAILABLE}"
                            elif any(
                                notice in msg.get("text", "")
                                for notice in (
                                    TRANSFER_UNAVAILABLE,
                                    DEMO_TRANSFER_NOTICE,
                                    "Vui lòng không chuyển tiền.",
                                )
                            ):
                                msg["text"] = (
                                    f"{lead} Bạn có thể thanh toán qua VietQR bên dưới."
                                )
                        updated_arts.append(art_copy)
                        updated_arts.append(qr)
                        continue
            updated_arts.append(art_copy)
        msg["artifacts"] = updated_arts
