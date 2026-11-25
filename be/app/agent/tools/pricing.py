import logging
from typing import Any

from langchain_core.tools import tool
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Product
from app.services.pricing_core import ProductLike, compute_quote

logger = logging.getLogger(__name__)


class QuoteItem(BaseModel):
    sku: str = Field(..., description="Mã SKU sản phẩm thật (ví dụ: KB-001)")
    qty: int = Field(..., gt=0, description="Số lượng mua (> 0)")


@tool
async def calculate_quote(
    items: list[QuoteItem],
    installment_months: int | None = None,
) -> dict[str, Any]:
    """Tính báo giá chính xác tại Backend (kiểm kho, chiết khấu sỉ và trả góp 0% kỳ 3/6)."""
    try:
        skus = sorted({item.sku.strip().upper() for item in items if item.sku.strip()})
        products_map: dict[str, ProductLike] = {}
        if skus:
            async with SessionLocal() as session:
                rows = (
                    await session.execute(select(Product).where(Product.sku.in_(skus)))
                ).scalars().all()
                for row in rows:
                    products_map[row.sku.upper()] = ProductLike(
                        sku=row.sku,
                        name=row.name,
                        price=row.price,
                        stock=row.stock,
                        wholesale_min_qty=row.wholesale_min_qty,
                        wholesale_discount_pct=row.wholesale_discount_pct,
                    )

        raw_items = [{"sku": item.sku, "qty": item.qty} for item in items]
        quote = compute_quote(products_map, raw_items, installment_months=installment_months)
        return {"ok": True, **quote, "artifact": quote}
    except Exception:
        logger.exception("Failed to calculate quote")
        return {
            "ok": False,
            "error": "DB_ERROR",
            "message": "Không thể tính báo giá lúc này, anh/chị vui lòng thử lại sau ạ.",
        }
