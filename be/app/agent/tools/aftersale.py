from typing import Any

from langchain_core.tools import tool


@tool
async def verify_and_lookup_order(order_code: str, phone: str) -> dict[str, Any]:
    """Xác thực khớp mã đơn hàng và SĐT chủ đơn trước khi trả trạng thái và bảo hành."""
    return {
        "ok": False,
        "error": "NOT_IMPLEMENTED",
        "message": "Tính năng xác thực và tra cứu đơn hàng đang được hoàn thiện (issue #5).",
    }


@tool
async def upsert_support_ticket(
    summary: str,
    priority: str,
    order_code: str | None = None,
    existing_ticket_code: str | None = None,
) -> dict[str, Any]:
    """Tạo phiếu bảo hành (BH-xxxx) mới hoặc bổ sung nội dung vào phiếu đang mở nếu cùng sự cố."""
    return {
        "ok": False,
        "error": "NOT_IMPLEMENTED",
        "message": "Tính năng tạo/cập nhật phiếu bảo hành đang được hoàn thiện (issue #5).",
    }
