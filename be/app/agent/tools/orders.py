from typing import Any

from langchain_core.tools import tool


@tool
async def create_order_with_qr(
    name: str,
    phone: str,
    address: str,
    items: list[dict[str, Any]],
    payment_method: str,
    installment_months: int | None = None,
) -> dict[str, Any]:
    """Tạo đơn hàng chính thức (DH-xxxx), trừ tồn kho trong transaction và sinh mã VietQR động.
    Chỉ gọi sau khi đã xác nhận toàn bộ thông tin đơn hàng với khách ở một lượt riêng.
    """
    return {
        "ok": False,
        "error": "NOT_IMPLEMENTED",
        "message": "Tính năng tạo đơn hàng và sinh mã VietQR đang được hoàn thiện (issue #3).",
    }
