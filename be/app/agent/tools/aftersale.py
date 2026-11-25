import logging
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from langchain_core.tools import tool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.models import Customer, Order, Product, Ticket
from app.services.aftersale_core import (
    compute_warranty_status,
    format_ticket_code,
    merge_priority,
    prepare_order_lookup,
    prepare_ticket_upsert,
)
from app.services.customer_core import normalize_vn_phone

logger = logging.getLogger(__name__)

_VERIFICATION_FAILED_RESULT: dict[str, Any] = {
    "ok": False,
    "error": "VERIFICATION_FAILED",
    "message": (
        "Không tìm thấy đơn hàng hoặc số điện thoại chưa khớp với chủ đơn. "
        "Anh/chị kiểm tra lại mã đơn và SĐT giúp em ạ."
    ),
}


async def _verify_order_owner(
    session: AsyncSession, order_code: str, phone: str
) -> tuple[Order, Customer] | None:
    row = (
        await session.execute(
            select(Order, Customer)
            .outerjoin(Customer, Order.customer_id == Customer.id)
            .where(Order.order_code == order_code)
        )
    ).first()
    if row is None:
        return None
    order, customer = row
    customer_phone = normalize_vn_phone(customer.phone) if customer is not None else None
    if customer is None or customer_phone != phone:
        return None
    return order, customer


@tool
async def verify_and_lookup_order(order_code: str, phone: str) -> dict[str, Any]:
    """Xác thực khớp mã đơn hàng (DH-xxxx) và SĐT chủ đơn trước khi trả trạng thái và bảo hành.
    Bắt buộc có đồng thời mã đơn và SĐT; không tiết lộ thông tin đơn nếu chưa xác thực khớp.
    """
    try:
        data, err = prepare_order_lookup(order_code=order_code, phone=phone)
        if err is not None or data is None:
            return err or {
                "ok": False,
                "error": "INVALID_INPUT",
                "message": "Thông tin tra cứu đơn hàng chưa hợp lệ.",
            }

        async with SessionLocal() as session:
            verified = await _verify_order_owner(session, data.order_code, data.phone)
            if verified is None:
                return dict(_VERIFICATION_FAILED_RESULT)

            order, _customer = verified
            raw_items = list(order.items or [])
            skus = [str(it.get("sku", "")).strip().upper() for it in raw_items if it.get("sku")]
            warranty_map: dict[str, int] = {}
            if skus:
                prod_rows = (
                    await session.execute(
                        select(Product.sku, Product.warranty_months).where(Product.sku.in_(skus))
                    )
                ).all()
                warranty_map = {sku: int(months) for sku, months in prod_rows}

        items_warranty: list[dict[str, Any]] = []
        for item in raw_items:
            sku = str(item.get("sku", "")).strip()
            warranty_months = warranty_map.get(sku.upper(), warranty_map.get(sku, 12))
            status = compute_warranty_status(order.created_at, warranty_months)
            items_warranty.append(
                {
                    "sku": sku,
                    "name": str(item.get("name", "")),
                    "qty": int(item.get("qty", 1)),
                    **status,
                }
            )

        order_payload = {
            "order_code": order.order_code,
            "order_status": order.order_status,
            "payment_status": order.payment_status,
            "payment_method": order.payment_method,
            "installment_months": order.installment_months,
            "subtotal": int(order.subtotal),
            "discount": int(order.discount),
            "total": int(order.total),
            "created_at": order.created_at.isoformat(),
        }
    except Exception:
        logger.exception("Failed to verify and lookup order")
        return {
            "ok": False,
            "error": "DB_ERROR",
            "message": "Không thể tra cứu đơn hàng lúc này, anh/chị vui lòng thử lại sau ạ.",
        }

    return {
        "ok": True,
        "verified": True,
        "order_code": order_payload["order_code"],
        "order": order_payload,
        "items_warranty": items_warranty,
        "message": (
            f"Đã xác thực đơn {order_payload['order_code']} "
            f"(trạng thái: {order_payload['order_status']}, "
            f"thanh toán: {order_payload['payment_status']})."
        ),
    }


@tool
async def upsert_support_ticket(
    summary: str,
    priority: str = "normal",
    order_code: str | None = None,
    existing_ticket_code: str | None = None,
    phone: str | None = None,
) -> dict[str, Any]:
    """Tạo phiếu bảo hành (BH-xxxx) mới hoặc gộp thêm nội dung vào phiếu đang mở nếu cùng sự cố.
    Khi gắn mã đơn (DH-xxxx) hoặc gộp phiếu (BH-xxxx), bắt buộc truyền kèm SĐT chủ đơn để xác thực.
    Chỉ gọi sau khi đã hướng dẫn tự xử lý lỗi cơ bản theo FAQ mà khách vẫn cần hỗ trợ kỹ thuật.
    """
    try:
        data, err = prepare_ticket_upsert(
            summary=summary,
            priority=priority,
            order_code=order_code,
            existing_ticket_code=existing_ticket_code,
            phone=phone,
        )
        if err is not None or data is None:
            return err or {
                "ok": False,
                "error": "INVALID_INPUT",
                "message": "Thông tin phiếu bảo hành chưa hợp lệ.",
            }

        new_comment = {
            "text": data.summary,
            "created_at": datetime.now(UTC).isoformat(),
        }

        async with SessionLocal() as session:
            async with session.begin():
                verified_order_code: str | None = None
                if data.order_code is not None:
                    assert data.phone is not None
                    if await _verify_order_owner(session, data.order_code, data.phone) is None:
                        return dict(_VERIFICATION_FAILED_RESULT)
                    verified_order_code = data.order_code

                ticket: Ticket | None = None
                if data.existing_ticket_code is not None:
                    assert data.phone is not None
                    ticket = (
                        await session.execute(
                            select(Ticket)
                            .where(
                                Ticket.code == data.existing_ticket_code,
                                Ticket.kind == "warranty",
                                Ticket.status.in_(("open", "in_progress")),
                            )
                            .with_for_update()
                        )
                    ).scalars().first()
                    if ticket is None:
                        return {
                            "ok": False,
                            "error": "TICKET_NOT_FOUND",
                            "message": (
                                f"Không tìm thấy phiếu bảo hành {data.existing_ticket_code} "
                                "đang mở."
                            ),
                        }
                    if ticket.order_code is not None:
                        if (
                            ticket.order_code != verified_order_code
                            and await _verify_order_owner(session, ticket.order_code, data.phone)
                            is None
                        ):
                            return dict(_VERIFICATION_FAILED_RESULT)
                    else:
                        owner_phone = normalize_vn_phone(
                            (ticket.payload or {}).get("customer_phone")
                        )
                        if owner_phone is None or owner_phone != data.phone:
                            return dict(_VERIFICATION_FAILED_RESULT)

                if ticket is None and data.order_code is not None:
                    ticket = (
                        await session.execute(
                            select(Ticket)
                            .where(
                                Ticket.order_code == data.order_code,
                                Ticket.kind == "warranty",
                                Ticket.status.in_(("open", "in_progress")),
                            )
                            .order_by(Ticket.id.desc())
                            .limit(1)
                            .with_for_update()
                        )
                    ).scalars().first()

                if ticket is not None:
                    ticket.comments = [*list(ticket.comments or []), new_comment]
                    ticket.priority = merge_priority(ticket.priority, data.priority)
                    await session.flush()
                    action = "updated"
                else:
                    payload = {"customer_phone": data.phone} if data.phone else {}
                    ticket = Ticket(
                        code=f"PENDING-{uuid4().hex[:16]}",
                        kind="warranty",
                        order_code=data.order_code,
                        status="open",
                        priority=data.priority,
                        summary=data.summary,
                        payload=payload,
                        comments=[new_comment],
                    )
                    session.add(ticket)
                    await session.flush()
                    ticket.code = format_ticket_code(ticket.id)
                    await session.flush()
                    action = "created"

                comments_list = list(ticket.comments or [])
                ticket_data = {
                    "id": ticket.id,
                    "code": ticket.code,
                    "kind": ticket.kind,
                    "order_code": ticket.order_code,
                    "status": ticket.status,
                    "priority": ticket.priority,
                    "summary": ticket.summary,
                    "comments": comments_list,
                    "comment_count": len(comments_list),
                }
    except Exception:
        logger.exception("Failed to upsert support ticket")
        return {
            "ok": False,
            "error": "DB_ERROR",
            "message": "Không thể ghi nhận phiếu bảo hành lúc này, anh/chị vui lòng thử lại sau ạ.",
        }

    return {
        "ok": True,
        "action": action,
        "code": ticket_data["code"],
        "ticket": ticket_data,
        "message": (
            f"Đã gộp thêm thông tin vào phiếu bảo hành {ticket_data['code']} đang mở."
            if action == "updated"
            else f"Đã tạo phiếu bảo hành {ticket_data['code']}."
        ),
    }
