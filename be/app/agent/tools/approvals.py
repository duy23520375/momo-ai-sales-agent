import logging
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from sqlalchemy import or_, select

from app.db import SessionLocal
from app.models import Order, Ticket
from app.services.approval_core import (
    AWAITING_APPROVAL_STATUSES,
    discount_items_key,
    format_approval_code,
    prepare_approval_request,
)
from app.services.order_access import authorize_order_access
from app.services.payment_webhook_core import list_unmatched_transfer_candidates

logger = logging.getLogger(__name__)


@tool
async def request_owner_approval(
    kind: str,
    summary: str,
    order_code: str | None = None,
    requested_discount_pct: int | None = None,
    phone: str | None = None,
    *,
    config: RunnableConfig,
) -> dict[str, Any]:
    """Tạo yêu cầu chờ chủ shop duyệt (AP-xxxx) khi vượt thẩm quyền tự động.
    Tham số `kind` bắt buộc dùng một trong 3 giá trị:
    - `b2b_discount`: giảm giá sỉ >10%, bắt buộc `requested_discount_pct` (11–50) đúng mức
      khách xin (không tự đặt mức mặc định). `order_code` chỉ truyền khi đơn đó đang chờ thanh
      toán; với giỏ hàng mới (kể cả khách đã có đơn cũ) KHÔNG truyền mã đơn cũ mà gọi
      calculate_quote cho đúng sản phẩm và số lượng trước khi xin duyệt.
    - `receipt_review`: bill nghi giả/trùng mã, bắt buộc `order_code` tồn tại trong hệ thống.
    - `refund_exception`: đổi trả/hoàn tiền ngoài chính sách, bắt buộc `order_code` tồn tại.
    Khi truyền `order_code` của đơn cũ chưa tạo trong phiên hiện tại, truyền kèm `phone` chủ đơn.
    """
    try:
        data, err = prepare_approval_request(
            kind=kind,
            summary=summary,
            order_code=order_code,
            requested_discount_pct=requested_discount_pct,
        )
        if err is not None or data is None:
            return err or {
                "ok": False,
                "error": "INVALID_INPUT",
                "message": "Thông tin yêu cầu phê duyệt chưa hợp lệ.",
            }

        draft_payload: dict[str, Any] = {}
        summary = data.summary
        configurable = config.get("configurable") or {}
        raw_session_id = configurable.get("chat_session_id")
        chat_session_id = (
            raw_session_id if isinstance(raw_session_id, str) and raw_session_id else None
        )
        if data.approval_kind == "b2b_discount" and not data.order_code:
            if chat_session_id:
                basket = discount_items_key(configurable.get("discount_draft_items"))
                if not basket:
                    return {
                        "ok": False,
                        "error": "QUOTE_REQUIRED",
                        "message": "Cần báo giá đủ SKU và số lượng trước khi xin duyệt chiết khấu.",
                    }
                draft_payload = {"draft_session_id": chat_session_id, "draft_items": basket}
                scope = ", ".join(f"{sku} × {qty}" for sku, qty in sorted(basket.items()))
                summary = f"Giỏ hàng xin duyệt: {scope}. {summary}"

        new_comment = {
            "text": summary,
            "created_at": datetime.now(UTC).isoformat(),
        }

        async with SessionLocal() as session:
            async with session.begin():
                ticket: Ticket | None = None
                candidate_transfers: list[dict[str, Any]] | None = None
                if data.order_code is not None:
                    existing_order = (
                        await session.execute(
                            select(Order).where(Order.order_code == data.order_code).limit(1)
                        )
                    ).scalars().first()
                    if existing_order is None:
                        return {
                            "ok": False,
                            "error": "ORDER_NOT_FOUND",
                            "message": (
                                f"Không tìm thấy đơn hàng {data.order_code} trong hệ thống. "
                                "Anh/chị kiểm tra lại mã đơn giúp em ạ."
                            ),
                        }
                    denied = await authorize_order_access(
                        session,
                        existing_order,
                        order_code=data.order_code,
                        phone=phone,
                        config=config,
                    )
                    if denied is not None:
                        return denied
                    if data.approval_kind == "b2b_discount" and (
                        getattr(existing_order, "payment_status", None) != "pending"
                        or getattr(existing_order, "order_status", None)
                        in {"refund_approved", "cancelled"}
                    ):
                        # A paid/closed order can no longer be repriced: never reopen an old
                        # order's discount for a new purchase (it carried the old % over).
                        return {
                            "ok": False,
                            "error": "ORDER_NOT_DISCOUNTABLE",
                            "message": (
                                f"Đơn {data.order_code} đã thanh toán hoặc đã đóng nên không xin "
                                "thêm chiết khấu được. Với giỏ hàng mới, hãy gọi calculate_quote "
                                "cho đúng SKU và số lượng rồi gửi lại yêu cầu không kèm order_code."
                            ),
                        }

                    if data.approval_kind == "receipt_review":
                        # Customer says they paid but the order is not settled (e.g. wrong
                        # transfer content): attach same-amount unmatched bank transfers for the
                        # owner. Kept in the ticket payload only, never returned to the LLM.
                        claimed_total = getattr(existing_order, "total", None)
                        if isinstance(claimed_total, int) and not isinstance(claimed_total, bool):
                            candidate_transfers = await list_unmatched_transfer_candidates(
                                session, amount=claimed_total
                            )

                    kind_filter = (
                        or_(
                            Ticket.payload["approval_kind"].astext == "b2b_discount",
                            Ticket.payload["approval_kind"].astext.is_(None),
                        )
                        if data.approval_kind == "b2b_discount"
                        else Ticket.payload["approval_kind"].astext == data.approval_kind
                    )
                    open_tickets = (
                        await session.execute(
                            select(Ticket)
                            .where(
                                Ticket.kind == "approval",
                                Ticket.status.in_(AWAITING_APPROVAL_STATUSES),
                                Ticket.order_code == data.order_code,
                                kind_filter,
                            )
                            .order_by(Ticket.id.desc())
                            .with_for_update()
                        )
                    ).scalars().all()
                    # Merge only into a request raised from this same chat: a new chat must not
                    # append its note to (or inherit the % of) another chat's ticket.
                    ticket = next(
                        (
                            t
                            for t in open_tickets
                            if (t.payload or {}).get("chat_session_id") == chat_session_id
                        ),
                        None,
                    )
                elif (
                    data.approval_kind == "b2b_discount"
                    and chat_session_id
                    and draft_payload.get("draft_items")
                ):
                    target_basket = draft_payload["draft_items"]
                    open_drafts = (
                        await session.execute(
                            select(Ticket)
                            .where(
                                Ticket.kind == "approval",
                                Ticket.status.in_(AWAITING_APPROVAL_STATUSES),
                                Ticket.order_code.is_(None),
                                Ticket.payload["approval_kind"].astext == "b2b_discount",
                                Ticket.payload["draft_session_id"].astext == chat_session_id,
                            )
                            .order_by(Ticket.id.desc())
                            .with_for_update()
                        )
                    ).scalars().all()
                    ticket = next(
                        (
                            t
                            for t in open_drafts
                            if t.order_code is None
                            and (t.payload or {}).get("draft_session_id") == chat_session_id
                            and (t.payload or {}).get("draft_items") == target_basket
                        ),
                        None,
                    )

                if ticket is not None:
                    ticket.comments = [*list(ticket.comments or []), new_comment]
                    ticket.summary = summary
                    payload = dict(ticket.payload or {})
                    payload["approval_kind"] = data.approval_kind
                    if data.requested_discount_pct is not None:
                        payload["requested_discount_pct"] = data.requested_discount_pct
                    if candidate_transfers is not None:
                        payload["candidate_transfers"] = candidate_transfers
                    ticket.payload = payload
                    await session.flush()
                    action = "updated"
                else:
                    payload = {
                        "approval_kind": data.approval_kind,
                        "requested_discount_pct": data.requested_discount_pct,
                        **draft_payload,
                    }
                    if chat_session_id:
                        payload["chat_session_id"] = chat_session_id
                    if candidate_transfers is not None:
                        payload["candidate_transfers"] = candidate_transfers
                    ticket = Ticket(
                        code=f"PENDING-{uuid4().hex[:16]}",
                        kind="approval",
                        order_code=data.order_code,
                        status="pending",
                        priority=data.priority,
                        summary=summary,
                        payload=payload,
                        comments=[new_comment],
                    )
                    session.add(ticket)
                    await session.flush()
                    ticket.code = format_approval_code(ticket.id)
                    await session.flush()
                    action = "created"

                saved_payload = dict(ticket.payload or {})
                approval_data = {
                    "id": ticket.id,
                    "code": ticket.code,
                    "approval_kind": saved_payload.get("approval_kind", data.approval_kind),
                    "order_code": ticket.order_code,
                    "status": ticket.status,
                    "priority": ticket.priority,
                    "summary": ticket.summary,
                    "requested_discount_pct": saved_payload.get("requested_discount_pct"),
                    "comments": list(ticket.comments or []),
                }
    except Exception:
        logger.exception("Failed to request owner approval")
        return {
            "ok": False,
            "error": "DB_ERROR",
            "message": "Không thể gửi yêu cầu duyệt lúc này, anh/chị vui lòng thử lại sau ạ.",
        }

    return {
        "ok": True,
        "action": action,
        "code": approval_data["code"],
        "approval": approval_data,
        "message": (
            f"Đã cập nhật thêm thông tin vào yêu cầu duyệt {approval_data['code']}."
            if action == "updated"
            else f"Đã tạo yêu cầu {approval_data['code']} chuyển chủ shop xem xét và phản hồi sớm."
        ),
    }
