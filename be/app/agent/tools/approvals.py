from typing import Any

from langchain_core.tools import tool


@tool
async def request_owner_approval(
    kind: str,
    summary: str,
    order_code: str | None = None,
    requested_discount_pct: int | None = None,
) -> dict[str, Any]:
    """Tạo yêu cầu chờ chủ shop duyệt (AP-xxxx) cho giảm giá sỉ >10%, bill nghi giả hoặc đổi trả."""
    return {
        "ok": False,
        "error": "NOT_IMPLEMENTED",
        "message": "Tính năng gửi yêu cầu chờ chủ shop duyệt đang được hoàn thiện (issue #6).",
    }
