"""Bot chủ động nhắn khách khi Chủ shop duyệt/từ chối phiếu AP-xxxx.

Luồng: quyết định của Chủ shop (bàn điều hành hoặc webhook) -> `stage_decision_notices` ghi một
tin nhắn trợ lý vào đúng các phiên chat đã hiện phiếu đó trong savepoint của transaction quyết
định -> `sync_agent_memory` chép lời nhắn
và dữ liệu đối chiếu số tiền vào bộ nhớ LangGraph để lượt chat sau Agent lẫn Guardrail đều hiểu.

Mọi con số tiền đều do Backend tính (`compute_quote`, tổng đơn trong DB), không qua LLM.
Chi tiết đơn / mã VietQR chỉ đính kèm cho phiên chat đã xác thực quyền sở hữu đơn hàng đó.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChatMessage, ChatSession, Order, Product, Ticket
from app.services.pricing_core import ProductLike, compute_quote
from app.services.vietqr import DEMO_TRANSFER_NOTICE, TRANSFER_UNAVAILABLE

logger = logging.getLogger(__name__)

NOTIFIED_KEY = "customer_notified_at"
PROACTIVE_EVENT = "approval_decided"
_PAYABLE_METHODS = {"vietqr", "installment"}
_CLOSED_ORDER_STATUSES = {"refund_approved", "cancelled"}


@dataclass(frozen=True)
class DecisionNotice:
    session_id: str
    text: str
    turn_id: str = ""
    grounding: dict[str, Any] | None = None


def _vnd(amount: int) -> str:
    return f"{int(amount):,}₫".replace(",", ".")


def _approval_artifact(ticket: Ticket, customer_message: str) -> dict[str, Any]:
    payload = dict(ticket.payload or {})
    pct = payload.get("approved_discount_pct")
    return {
        "type": "approval",
        "action": "decided",
        "code": str(ticket.code),
        "approval_kind": str(payload.get("approval_kind") or "b2b_discount"),
        "order_code": ticket.order_code,
        "status": str(ticket.status),
        "priority": str(ticket.priority),
        "summary": str(ticket.summary),
        "requested_discount_pct": payload.get("requested_discount_pct"),
        "approved_discount_pct": pct if type(pct) is int else None,
        "customer_message": customer_message,
    }


def _order_artifact(order: Any) -> dict[str, Any]:
    return {
        "type": "order",
        "order_code": str(order.order_code),
        "order_status": str(order.order_status),
        "payment_status": str(order.payment_status),
        "payment_method": str(order.payment_method),
        "installment_months": order.installment_months,
        "subtotal": int(order.subtotal),
        "discount": int(order.discount),
        "total": int(order.total),
        "items": list(order.items or []),
    }


def _build_grounding(artifacts: list[dict[str, Any]]) -> dict[str, Any]:
    """Trích xuất mã đơn/phiếu, SKU và số tiền đã gửi trong lời nhắn chủ động cho Guardrails."""
    codes: list[str] = []
    skus: list[str] = []
    amounts: list[int] = []
    for art in artifacts:
        if not isinstance(art, dict):
            continue
        for code_key in ("code", "order_code", "approval_code"):
            val = art.get(code_key)
            if isinstance(val, str) and val:
                codes.append(val)
        for money_key in ("subtotal", "discount", "total", "amount"):
            val = art.get(money_key)
            if type(val) is int:
                amounts.append(val)
        for line in art.get("lines") or art.get("items") or []:
            if not isinstance(line, dict):
                continue
            if isinstance(line.get("sku"), str) and line["sku"]:
                skus.append(line["sku"])
            for line_key in ("unit_price", "line_total"):
                val = line.get(line_key)
                if type(val) is int:
                    amounts.append(val)
    return {"codes": codes, "skus": skus, "amounts": amounts}


def compose_decision_message(
    ticket: Ticket,
    *,
    order: Any | None = None,
    order_verified: bool = True,
    draft_quote: dict[str, Any] | None = None,
    qr_artifact: dict[str, Any] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Soạn lời nhắn + thẻ artifact cho khách từ quyết định đã lưu (hàm thuần, dễ test)."""
    payload = dict(ticket.payload or {})
    kind = str(payload.get("approval_kind") or "b2b_discount")
    code = str(ticket.code)
    approved = ticket.status == "approved"
    pct = payload.get("approved_discount_pct")
    requested = payload.get("requested_discount_pct")
    order_code = str(order.order_code) if order is not None else ticket.order_code
    extra: list[dict[str, Any]] = []

    if kind == "b2b_discount" and approved:
        pct_text = f"chiết khấu {pct}%" if type(pct) is int else "yêu cầu chiết khấu"
        card_msg = f"Chủ shop đã duyệt {pct_text}."
        if (
            order is not None
            and order.payment_status == "pending"
            and order.order_status not in _CLOSED_ORDER_STATUSES
        ):
            if not order_verified:
                text = (
                    f"Dạ em báo tin vui: chủ shop đã duyệt {pct_text} cho đơn {order_code} "
                    f"(phiếu {code}) ạ. Anh/chị nhắn giúp em số điện thoại đặt đơn {order_code} "
                    "để em xác thực và gửi lại thông tin đơn theo giá mới nhé."
                )
                card_msg += " Nhắn số điện thoại đặt đơn để xem thông tin theo giá mới."
            else:
                text = (
                    f"Dạ em báo tin vui: chủ shop đã duyệt {pct_text} cho đơn {order_code} "
                    f"(phiếu {code}) ạ. Tổng thanh toán mới của đơn là {_vnd(order.total)}"
                    f" (đã giảm {_vnd(order.discount)})."
                )
                extra.append(_order_artifact(order))
                if qr_artifact and qr_artifact.get("is_demo"):
                    text += f" {DEMO_TRANSFER_NOTICE}"
                elif qr_artifact and qr_artifact.get("url"):
                    text += (
                        " Mã VietQR bên dưới đã cập nhật đúng số tiền mới, "
                        "anh/chị quét giúp em nhé."
                    )
                    card_msg += " Bạn có thể thanh toán qua VietQR bên dưới."
                elif order.payment_method == "cod":
                    text += " Anh/chị thanh toán theo tổng mới này khi nhận hàng giúp em nhé."
                else:
                    text += f" {TRANSFER_UNAVAILABLE}"
                if qr_artifact is not None:
                    extra.append(qr_artifact)
        elif order is not None:
            text = (
                f"Dạ chủ shop đã duyệt {pct_text} cho phiếu {code} ạ. Tuy nhiên đơn {order_code} "
                "đã được thanh toán hoặc đã đóng trước đó nên không đổi giá lại được. Anh/chị "
                "nhắn em nếu muốn lên giỏ hàng mới để em báo giá nhé."
            )
        elif draft_quote is not None and not draft_quote.get("warnings"):
            text = (
                f"Dạ em báo tin vui: chủ shop đã duyệt {pct_text} cho yêu cầu {code} ạ. "
                f"Giỏ hàng của anh/chị sau ưu đãi còn {_vnd(draft_quote['total'])} "
                f"(đã giảm {_vnd(draft_quote['discount'])}). Anh/chị nhắn \"chốt đơn\" kèm "
                "thông tin nhận hàng để em lên đơn theo giá đã duyệt nhé."
            )
            card_msg += " Bạn có thể nhắn \"chốt đơn\" để đặt hàng theo giá đã duyệt."
            extra.append(
                {
                    **draft_quote,
                    "approval_code": code,
                    "approved_discount_pct": pct if type(pct) is int else None,
                }
            )
        else:
            text = (
                f"Dạ chủ shop đã duyệt {pct_text} cho yêu cầu {code} ạ. Giỏ hàng vừa có thay đổi "
                "về tồn kho, anh/chị nhắn em để em kiểm tra và báo giá lại theo mức mới nhé."
            )
    elif kind == "b2b_discount":
        req_text = f"mức chiết khấu {requested}%" if type(requested) is int else "mức chiết khấu"
        card_msg = "Chủ shop đã từ chối yêu cầu này."
        text = f"Dạ rất tiếc, chủ shop chưa thể duyệt {req_text} cho yêu cầu {code} ạ."
        if draft_quote is not None and not draft_quote.get("warnings"):
            if draft_quote.get("discount"):
                text += (
                    " Giỏ hàng vẫn được giữ ưu đãi sỉ tự động, tổng hiện tại là "
                    f"{_vnd(draft_quote['total'])} (đã giảm {_vnd(draft_quote['discount'])})."
                )
            else:
                text += f" Tổng giỏ hàng theo giá niêm yết là {_vnd(draft_quote['total'])}."
            extra.append(draft_quote)
        text += " Anh/chị muốn em chốt đơn theo giá này hay điều chỉnh giỏ hàng không ạ?"
    elif kind == "receipt_review" and approved:
        if payload.get("excess_transfer"):
            card_msg = "Chủ shop đã xử lý phiếu rà soát khoản chuyển cần hoàn."
            text = (
                f"Dạ chủ shop đã xử lý phiếu rà soát khoản chuyển cần hoàn {code} "
                f"cho đơn {order_code} ạ. Trạng thái đơn được giữ nguyên."
            )
        elif (
            order is not None
            and order.payment_status == "paid"
            and order.order_status not in _CLOSED_ORDER_STATUSES
        ):
            card_msg = "Chủ shop đã xác nhận thanh toán."
            text = (
                f"Dạ chủ shop đã đối chiếu và xác nhận thanh toán cho đơn {order_code} "
                f"(phiếu {code}) ạ."
            )
        else:
            card_msg = "Chủ shop đã xử lý phiếu rà soát giao dịch."
            text = f"Dạ chủ shop đã xử lý phiếu rà soát {code} cho đơn {order_code} ạ."
        if order is not None and order_verified:
            extra.append(_order_artifact(order))
    elif kind == "receipt_review":
        if payload.get("excess_transfer"):
            card_msg = "Chủ shop chưa duyệt phiếu rà soát khoản chuyển cần hoàn."
            text = f"Dạ {card_msg} Phiếu {code} của đơn {order_code} ạ."
        else:
            card_msg = "Chủ shop chưa xác nhận được giao dịch này."
            text = (
                f"Dạ chủ shop chưa đối chiếu được khoản chuyển khoản cho đơn {order_code} (phiếu "
                f"{code}) ạ. Anh/chị kiểm tra lại giúp em số tiền và nội dung chuyển khoản có đúng "
                "mã đơn không, hoặc gửi ảnh biên lai rõ hơn để em hỗ trợ tiếp nhé."
            )
    elif approved:
        card_msg = "Chủ shop đã chấp thuận yêu cầu đổi trả/hoàn tiền."
        text = (
            f"Dạ chủ shop đã chấp thuận yêu cầu đổi trả/hoàn tiền cho đơn {order_code} (phiếu "
            f"{code}) ạ. Bộ phận chăm sóc khách hàng sẽ liên hệ anh/chị để hướng dẫn gửi hàng "
            "và hoàn tiền."
        )
    else:
        card_msg = "Chủ shop đã từ chối yêu cầu này."
        text = (
            f"Dạ em rất tiếc, chủ shop chưa thể chấp thuận yêu cầu đổi trả/hoàn tiền ngoài chính "
            f"sách cho đơn {order_code} (phiếu {code}) ạ. Nếu sản phẩm đang gặp lỗi, em có thể "
            "hỗ trợ mở phiếu bảo hành cho anh/chị ngay."
        )

    return text, [_approval_artifact(ticket, card_msg), *extra]


async def _sessions_showing_ticket(session: AsyncSession, ticket: Ticket) -> list[str]:
    """Các phiên chat đã nhận thẻ phiếu này (kể cả phiếu tạo từ tool đối soát biên lai)."""
    payload = dict(ticket.payload or {})
    ids: set[str] = {
        str(payload[key])
        for key in ("chat_session_id", "draft_session_id")
        if isinstance(payload.get(key), str) and payload[key]
    }
    shown = [
        ChatMessage.trace["artifacts"].contains([{"type": "approval", "code": str(ticket.code)}])
    ]
    if ids:
        shown.append(ChatMessage.session_id.in_(sorted(ids)))
    rows = (
        await session.execute(
            select(ChatMessage.session_id)
            .where(ChatMessage.role == "assistant", or_(*shown))
            .distinct()
        )
    ).scalars().all()
    # Only sessions that really exist can receive a message (FK on chat_messages).
    found = {str(sid) for sid in rows}
    if ids - found:
        existing = (
            await session.execute(
                select(ChatSession.id).where(ChatSession.id.in_(sorted(ids - found)))
            )
        ).scalars().all()
        found |= {str(sid) for sid in existing}
    return sorted(found)


def _trace_verifies_order(trace: Any, order_code: str) -> bool:
    if not isinstance(trace, dict):
        return False
    for art in trace.get("artifacts") or []:
        if not isinstance(art, dict) or art.get("order_code") != order_code:
            continue
        if art.get("type") in {"qr", "vietqr"}:
            return True
        if art.get("type") == "order" and isinstance(art.get("items_warranty"), list):
            return True
    for tc in trace.get("tool_calls") or []:
        if (
            isinstance(tc, dict)
            and tc.get("name") == "create_order_with_qr"
            and tc.get("ok") is True
            and str(tc.get("summary") or "").startswith(f"Đơn {order_code}")
        ):
            return True
    return False


async def _verified_sessions_for_order(
    session: AsyncSession, session_ids: list[str], order: Any
) -> set[str]:
    """Chỉ phiên đã tạo đơn, đã xác thực SĐT chủ đơn, hoặc thuộc đúng customer_id mới nhận
    chi tiết sản phẩm / tổng tiền / VietQR của đơn hàng."""
    order_code = str(getattr(order, "order_code", "") or "")
    if not session_ids or not order_code:
        return set()
    verified: set[str] = set()
    order_customer_id = getattr(order, "customer_id", None)
    if type(order_customer_id) is int:
        sess_rows = (
            await session.execute(select(ChatSession).where(ChatSession.id.in_(session_ids)))
        ).scalars().all()
        for chat_sess in sess_rows:
            if getattr(chat_sess, "customer_id", None) == order_customer_id and getattr(
                chat_sess, "id", None
            ):
                verified.add(str(chat_sess.id))

    remaining = [sid for sid in session_ids if sid not in verified]
    if remaining:
        msg_rows = (
            await session.execute(
                select(ChatMessage).where(
                    ChatMessage.session_id.in_(remaining),
                    ChatMessage.role == "assistant",
                )
            )
        ).scalars().all()
        for msg in msg_rows:
            sid = getattr(msg, "session_id", None)
            if isinstance(sid, str) and _trace_verifies_order(
                getattr(msg, "trace", None), order_code
            ):
                verified.add(sid)
    return verified


async def _draft_quote(session: AsyncSession, ticket: Ticket) -> dict[str, Any] | None:
    payload = dict(ticket.payload or {})
    basket = payload.get("draft_items")
    if ticket.order_code or not isinstance(basket, dict) or not basket:
        return None
    rows = (
        await session.execute(select(Product).where(Product.sku.in_(sorted(basket))))
    ).scalars().all()
    products = {
        str(p.sku).upper(): ProductLike(
            sku=p.sku,
            name=p.name,
            price=p.price,
            stock=p.stock,
            wholesale_min_qty=p.wholesale_min_qty if p.wholesale_min_qty is not None else 10,
            wholesale_discount_pct=(
                p.wholesale_discount_pct if p.wholesale_discount_pct is not None else 5
            ),
        )
        for p in rows
    }
    pct = payload.get("approved_discount_pct") if ticket.status == "approved" else None
    return compute_quote(
        products,
        [{"sku": sku, "qty": qty} for sku, qty in sorted(basket.items())],
        approved_discount_pct=pct if type(pct) is int else None,
    )


async def stage_decision_notices(
    session: AsyncSession,
    ticket: Ticket,
    *,
    order: Any | None = None,
) -> list[DecisionNotice]:
    """Ghi lời nhắn chủ động vào các phiên chat liên quan; gọi bên trong transaction quyết định.

    Idempotent: phiếu đã nhắn khách (`payload.customer_notified_at`) sẽ không nhắn lại.
    """
    payload = dict(ticket.payload or {})
    if ticket.status not in {"approved", "rejected"} or payload.get(NOTIFIED_KEY):
        return []
    session_ids = await _sessions_showing_ticket(session, ticket)
    if not session_ids:
        return []

    if order is None and ticket.order_code:
        order = (
            await session.execute(
                select(Order).where(Order.order_code == ticket.order_code).limit(1)
            )
        ).scalars().first()
    verified_sessions = (
        await _verified_sessions_for_order(session, session_ids, order)
        if order is not None
        else set(session_ids)
    )
    origin_sid = payload.get("chat_session_id")
    if (
        order is not None
        and isinstance(origin_sid, str)
        and origin_sid in session_ids
        and ticket.order_code == order.order_code
    ):
        # request_owner_approval chỉ gắn chat_session_id sau khi qua authorize_order_access.
        verified_sessions.add(origin_sid)
    draft_quote = await _draft_quote(session, ticket) if order is None else None
    qr_artifact: dict[str, Any] | None = None
    if (
        order is not None
        and str(payload.get("approval_kind") or "b2b_discount") == "b2b_discount"
        and ticket.status == "approved"
        and order.payment_method in _PAYABLE_METHODS
        and order.payment_status == "pending"
        and order.order_status not in _CLOSED_ORDER_STATUSES
        and int(order.total) > 0
    ):
        from app.services.session_store import _approval_payment_qr

        qr_artifact = _approval_payment_qr(order, str(ticket.code), None)

    turn_id = f"proactive-{ticket.code}"
    now = datetime.now(UTC)
    notices: list[DecisionNotice] = []
    for sid in session_ids:
        is_verified = sid in verified_sessions
        text, artifacts = compose_decision_message(
            ticket,
            order=order,
            order_verified=is_verified,
            draft_quote=draft_quote,
            qr_artifact=qr_artifact if is_verified else None,
        )
        session.add(
            ChatMessage(
                session_id=sid,
                role="assistant",
                content=text,
                trace={
                    "turn_id": turn_id,
                    "proactive": True,
                    "event": PROACTIVE_EVENT,
                    "approval_code": str(ticket.code),
                    "tools": [],
                    "tool_calls": [],
                    "guardrail": None,
                    "artifacts": artifacts,
                },
            )
        )
        notices.append(
            DecisionNotice(
                session_id=sid,
                text=text,
                turn_id=turn_id,
                grounding=_build_grounding(artifacts),
            )
        )
    await session.execute(
        update(ChatSession).where(ChatSession.id.in_(session_ids)).values(updated_at=now)
    )
    payload[NOTIFIED_KEY] = now.isoformat()
    payload["customer_notified_sessions"] = session_ids
    ticket.payload = payload
    return notices


async def sync_agent_memory(notices: list[DecisionNotice]) -> None:
    """Chép lời nhắn chủ động vào checkpoint LangGraph (chạy sau commit, không bao giờ raise)."""
    if not notices:
        return
    from langchain_core.messages import AIMessage

    from app.agent.graph import get_graph
    from app.api.chat import _get_session_lock

    graph = get_graph()
    for notice in notices:
        try:
            state_update: dict[str, Any] = {
                "messages": [AIMessage(content=notice.text, additional_kwargs={"proactive": True})],
                "guard_result": {
                    "passed": True,
                    "violations": [],
                    "retried": False,
                    "final": True,
                },
            }
            if notice.grounding:
                state_update["tool_records"] = [
                    {
                        "turn_id": notice.turn_id or "proactive",
                        "tool_call_id": notice.turn_id or "proactive",
                        "name": "proactive_approval_notice",
                        "ok": True,
                        "output": notice.grounding,
                    }
                ]
            async with _get_session_lock(notice.session_id):
                await graph.aupdate_state(
                    {"configurable": {"thread_id": notice.session_id}},
                    state_update,
                    as_node="guardrail",
                )
        except Exception:
            logger.warning(
                "Failed to sync proactive approval message into agent memory for %s",
                notice.session_id,
                exc_info=True,
            )
