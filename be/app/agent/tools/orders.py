import logging
from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from app.agent.tools.customer import _authenticated_customer_id
from app.agent.tools.pricing import QuoteItem
from app.db import SessionLocal
from app.services.order_core import CONFIRMATION_REQUIRED_RESULT, create_order_in_session

logger = logging.getLogger(__name__)


@tool
async def create_order_with_qr(
    name: str,
    phone: str,
    address: str,
    items: list[QuoteItem],
    payment_method: str = "vietqr",
    installment_months: int | None = None,
    confirmed_by_user: bool = False,
    *,
    config: RunnableConfig,
) -> dict[str, Any]:
    """Tạo đơn hàng chính thức (DH-xxxx), trừ tồn kho nguyên tử trong transaction và sinh mã VietQR.
    BẮT BUỘC chỉ gọi với confirmed_by_user=True sau khi khách đã xác nhận toàn bộ thông tin đơn hàng
    ở một lượt riêng trước đó. payment_method nhận 'vietqr', 'installment' hoặc 'cod'.
    """
    if not confirmed_by_user:
        return dict(CONFIRMATION_REQUIRED_RESULT)

    raw_items = [{"sku": item.sku, "qty": item.qty} for item in items]
    auth_id = _authenticated_customer_id(config)
    try:
        async with SessionLocal() as session:
            return await create_order_in_session(
                session,
                name=name,
                phone=phone,
                address=address,
                items=raw_items,
                payment_method=payment_method,
                installment_months=installment_months,
                confirmed_by_user=confirmed_by_user,
                authenticated_customer_id=auth_id,
            )
    except Exception:
        logger.exception("create_order_with_qr failed unexpectedly")
        return {
            "ok": False,
            "error": "ORDER_CREATION_FAILED",
            "message": (
                "Hệ thống gặp sự cố tạm thời khi tạo đơn hàng. "
                "Vui lòng thử lại sau ít phút ạ."
            ),
        }
