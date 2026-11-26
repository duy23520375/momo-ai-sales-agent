"""Đọc/ghi hồ sơ tài khoản khách hàng (dùng chung cho API /api/auth và ngữ cảnh của Agent)."""

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.models import Customer, Order

logger = logging.getLogger(__name__)

# Các trường hồ sơ lưu trong cột JSONB `customers.profile` (cùng khóa với save_customer_profile).
PROFILE_TEXT_FIELDS = ("address", "company", "tax_id", "device")


def serialize_customer(customer: Customer) -> dict[str, Any]:
    profile = customer.profile if isinstance(customer.profile, dict) else {}
    return {
        "id": customer.id,
        "name": customer.name,
        "phone": customer.phone,
        "email": customer.email,
        "customer_type": customer.customer_type,
        "address": profile.get("address"),
        "company": profile.get("company"),
        "tax_id": profile.get("tax_id"),
        "device": profile.get("device"),
        "created_at": customer.created_at.isoformat() if customer.created_at else None,
    }


def serialize_order(order: Order) -> dict[str, Any]:
    return {
        "order_code": order.order_code,
        "items": list(order.items or []),
        "subtotal": int(order.subtotal),
        "discount": int(order.discount),
        "total": int(order.total),
        "payment_method": order.payment_method,
        "installment_months": order.installment_months,
        "payment_status": order.payment_status,
        "order_status": order.order_status,
        "shipping_address": order.shipping_address,
        "created_at": order.created_at.isoformat() if order.created_at else None,
    }


async def list_customer_orders(
    session: AsyncSession, customer_id: int, limit: int = 20
) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(Order)
            .where(Order.customer_id == customer_id)
            .order_by(Order.id.desc())
            .limit(limit)
        )
    ).scalars().all()
    return [serialize_order(order) for order in rows]


async def load_customer_context(customer_id: int) -> dict[str, Any] | None:
    """Hồ sơ + 3 đơn gần nhất của khách đã đăng nhập để đưa vào ngữ cảnh Agent."""
    try:
        async with SessionLocal() as session:
            customer = await session.get(Customer, customer_id)
            if customer is None or not customer.password_hash:
                return None
            data = serialize_customer(customer)
            data["recent_orders"] = await list_customer_orders(session, customer_id, limit=3)
            return data
    except Exception:
        logger.warning("Failed to load customer context for %s", customer_id, exc_info=True)
        return None
