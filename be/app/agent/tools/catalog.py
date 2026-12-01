import logging
from typing import Any

from langchain_core.tools import tool

from app.db import ReadSessionLocal
from app.rag.retrieve import search_faqs as rag_search_faqs
from app.rag.retrieve import search_products as rag_search_products

logger = logging.getLogger(__name__)


@tool
async def search_products(
    query: str,
    category: str | None = None,
    max_price: int | None = None,
) -> dict[str, Any]:
    """Tìm kiếm sản phẩm công nghệ trong kho bằng GraphRAG (vector + từ khóa + 1-hop phụ kiện).
    Luôn gọi tool này trước khi tư vấn tên sản phẩm, thông số, giá bán hoặc tồn kho.
    Để tra cứu đúng một mã, truyền query chỉ chứa SKU; sản phẩm liên quan nằm trong related.
    Các nhóm `category` hợp lệ: 'Bàn phím cơ', 'Chuột máy tính', 'Hub & Cáp chuyển',
    'Sạc & Nguồn', 'Tai nghe', 'Phụ kiện bàn làm việc', 'Giá đỡ & Arm màn hình',
    'Webcam & Micro', 'Tổ chức & Vệ sinh' (để None nếu không chắc nhóm).
    """
    try:
        async with ReadSessionLocal() as session:
            items = await rag_search_products(
                session=session,
                query=query,
                category=category,
                max_price=max_price,
                k=5,
            )
    except Exception:
        logger.exception("Failed to search products")
        return {
            "ok": False,
            "error": "DB_ERROR",
            "message": "Không thể tra cứu sản phẩm lúc này, anh/chị vui lòng thử lại sau ạ.",
        }

    artifact_items = [
        {
            "sku": item["sku"],
            "name": item["name"],
            "price": item["price"],
            "stock": item["stock"],
            "image_url": item.get("image_url"),
            "related": item.get("related", []),
        }
        for item in items
    ]
    return {
        "ok": True,
        "items": items,
        "artifact": {"type": "products", "items": artifact_items},
    }


@tool
async def search_faq(query: str) -> dict[str, Any]:
    """Tra cứu chính sách bảo hành, đổi mới, vận chuyển, trả góp 0%, sỉ và sửa lỗi."""
    try:
        async with ReadSessionLocal() as session:
            items = await rag_search_faqs(session=session, query=query, k=3)
        return {"ok": True, "items": items}
    except Exception:
        logger.exception("Failed to search FAQs")
        return {
            "ok": False,
            "error": "DB_ERROR",
            "message": "Không thể tra cứu chính sách lúc này, anh/chị vui lòng thử lại sau ạ.",
        }
