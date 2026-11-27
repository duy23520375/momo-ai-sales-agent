"""Đọc/ghi hồ sơ tài khoản khách hàng (dùng chung cho API /api/auth và ngữ cảnh của Agent)."""

import logging
import unicodedata
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.models import ChatSession, Customer, Order
from app.services.auth_core import token_from_header, token_matches

logger = logging.getLogger(__name__)

# Các trường hồ sơ lưu trong cột JSONB `customers.profile` (cùng khóa với save_customer_profile).
PROFILE_TEXT_FIELDS = ("address", "company", "tax_id", "device")


def clean_profile_text(raw: str | None, max_length: int) -> str | None:
    """Chuẩn hóa NFKC, loại bỏ ký tự điều khiển, gộp xuống dòng về 1 khoảng trắng và khử dấu
    ngoặc vuông tiêu đề để không thể chèn khối giả kiểu '[HỆ THỐNG]...' vào SystemMessage."""
    if raw is None:
        return None
    normalized = unicodedata.normalize("NFKC", str(raw))
    without_ctrl = "".join(
        " " if ch.isspace() else ch
        for ch in normalized
        if ch.isspace() or unicodedata.category(ch)[0] != "C"
    )
    value = " ".join(without_ctrl.split()).replace("[", "(").replace("]", ")")[:max_length].strip()
    return value or None


async def authenticated_customer(
    session: AsyncSession, authorization: str | None
) -> Customer | None:
    """Khách của token Bearer, chỉ khi token còn hạn VÀ cấp cho đúng mật khẩu hiện tại."""
    claims = token_from_header(authorization)
    if claims is None:
        return None
    customer_id, tag = claims
    customer = await session.get(Customer, customer_id)
    if customer is None or not token_matches(tag, customer.password_hash):
        return None
    return customer


async def logged_in_claims(authorization: str | None) -> tuple[int | None, str | None]:
    """Trả (customer_id, password_tag) đã đối chiếu DB; sai/thu hồi → (None, None)."""
    claims = token_from_header(authorization)
    if claims is None:
        return None, None
    _, tag = claims
    try:
        async with SessionLocal() as session:
            customer = await authenticated_customer(session, authorization)
            return (customer.id, tag) if customer is not None else (None, None)
    except Exception:
        logger.warning("Failed to verify chat login token", exc_info=True)
        return None, None


async def logged_in_customer_id(authorization: str | None) -> int | None:
    """customer_id đã đối chiếu DB cho luồng chat; token sai/thu hồi/lỗi DB → khách vãng lai."""
    cid, _ = await logged_in_claims(authorization)
    return cid


async def get_session_account_owner(
    session_id: str,
    session: AsyncSession | None = None,
) -> tuple[int | None, bool]:
    """Kiểm tra chủ sở hữu của `chat_sessions`: trả `(customer_id, has_password)`.
    Nếu phiên thuộc tài khoản đã đặt mật khẩu (`has_password=True`), chỉ chính chủ mới được đọc/ghi.
    """
    clean_id = session_id.strip()
    if not clean_id:
        return None, False

    async def _query(db: AsyncSession) -> tuple[int | None, bool]:
        execute_fn = getattr(db, "execute", None)
        if execute_fn is None:
            return None, False
        row = (
            await execute_fn(
                select(ChatSession.customer_id, Customer.password_hash)
                .outerjoin(Customer, ChatSession.customer_id == Customer.id)
                .where(ChatSession.id == clean_id)
                .limit(1)
            )
        ).first()
        if row is None:
            return None, False
        try:
            owner_id, pwd_hash = row[0], row[1]
        except (IndexError, KeyError, TypeError):
            return None, False
        if not isinstance(owner_id, int) or isinstance(owner_id, bool):
            return None, False
        return owner_id, bool(pwd_hash)

    # Giống save_chat_turn & logged_in_claims: khi chạy ở chế độ InMemory (không có Postgres
    # như bộ test offline CI), lỗi kết nối DB được ghi log và rơi về phiên khách vãng lai.
    try:
        if session is not None:
            return await _query(session)
        async with SessionLocal() as opened:
            return await _query(opened)
    except Exception:
        logger.warning("Failed to inspect chat session owner for %s", clean_id, exc_info=True)
        return None, False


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


async def load_customer_context(
    customer_id: int,
    *,
    password_tag: str | None = None,
) -> dict[str, Any] | None:
    """Hồ sơ + 3 đơn gần nhất của khách đã đăng nhập để đưa vào ngữ cảnh Agent."""
    try:
        async with SessionLocal() as session:
            customer = await session.get(Customer, customer_id)
            if customer is None or not customer.password_hash:
                return None
            if password_tag is not None and not token_matches(password_tag, customer.password_hash):
                return None
            data = serialize_customer(customer)
            data["recent_orders"] = await list_customer_orders(session, customer_id, limit=3)
            return data
    except Exception:
        logger.warning("Failed to load customer context for %s", customer_id, exc_info=True)
        return None
