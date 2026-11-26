import logging
from typing import Any

from langchain_core.tools import tool
from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal
from app.models import Order
from app.services.aftersale_core import normalize_order_code
from app.services.receipt_core import (
    extract_receipt_from_image,
    verify_and_reconcile_receipt,
)
from app.services.upload_store import load_image_data_url

logger = logging.getLogger(__name__)


@tool
async def verify_payment_receipt(order_code: str, image_ref: str) -> dict[str, Any]:
    """Đọc ảnh biên lai bằng Vision, đối chiếu số tiền/nội dung và chặn trùng tx_ref."""
    norm_code = normalize_order_code(order_code)
    if norm_code is None:
        return {
            "ok": False,
            "error": "INVALID_ORDER_CODE",
            "message": "Mã đơn hàng chưa đúng định dạng DH-xxxx. Anh/chị kiểm tra lại giúp em ạ.",
        }

    clean_ref = (image_ref or "").strip()
    loaded = load_image_data_url(clean_ref)
    if loaded is None:
        return {
            "ok": False,
            "error": "IMAGE_NOT_FOUND",
            "message": "Không tìm thấy ảnh biên lai đính kèm. Anh/chị vui lòng tải lại ảnh ạ.",
        }
    stored, data_url = loaded

    try:
        async with SessionLocal() as session:
            existing_order_id = (
                await session.execute(
                    select(Order.id).where(Order.order_code == norm_code).limit(1)
                )
            ).scalars().first()
        if existing_order_id is None:
            return {
                "ok": False,
                "error": "ORDER_NOT_FOUND",
                "message": (
                    f"Không tìm thấy đơn hàng {norm_code} trong hệ thống. "
                    "Anh/chị kiểm tra lại mã đơn giúp em ạ."
                ),
            }

        extracted = await extract_receipt_from_image(stored.image_ref, data_url)
        # When live bank webhook (SePay) is active, user-uploaded bills cannot self-verify to paid
        # before funds arrive; synthetic sample:* test bills keep standalone demo verification.
        require_bank_webhook = bool(settings.payment_webhook_api_key.strip()) and not (
            stored.image_ref.startswith("sample:")
        )
        return await verify_and_reconcile_receipt(
            order_code=norm_code,
            image_ref=stored.image_ref,
            extracted=extracted,
            require_bank_webhook=require_bank_webhook,
        )
    except Exception:
        logger.exception("Failed to verify payment receipt for %s", norm_code)
        return {
            "ok": False,
            "error": "RECEIPT_VERIFY_ERROR",
            "message": (
                f"Hệ thống đang bận khi đối soát biên lai cho đơn {norm_code}. "
                "Anh/chị vui lòng thử lại sau ít phút ạ."
            ),
        }

