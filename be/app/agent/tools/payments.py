from typing import Any

from langchain_core.tools import tool


@tool
async def verify_payment_receipt(order_code: str, image_ref: str) -> dict[str, Any]:
    """Đọc ảnh biên lai chuyển khoản bằng Vision, đối chiếu số tiền và kiểm tra trùng tx_ref."""
    return {
        "ok": False,
        "error": "NOT_IMPLEMENTED",
        "message": (
            "Tính năng kiểm tra và chống bill chuyển khoản giả đang được hoàn thiện (issue #4)."
        ),
    }
