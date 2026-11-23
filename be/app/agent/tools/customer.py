from typing import Any

from langchain_core.tools import tool


@tool
async def save_customer_profile(
    name: str | None = None,
    phone: str | None = None,
    device: str | None = None,
    budget: int | None = None,
    customer_type: str | None = None,
) -> dict[str, Any]:
    """Lưu hoặc cập nhật hồ sơ khách hàng và nhận diện khách quen qua số điện thoại."""
    return {
        "ok": False,
        "error": "NOT_IMPLEMENTED",
        "message": "Tính năng lưu hồ sơ khách hàng đang được hoàn thiện (issue #2).",
    }
