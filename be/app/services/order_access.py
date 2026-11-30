"""Kiểm tra quyền sở hữu / xác thực đơn hàng chống IDOR cho các tool trong phiên chat."""

from typing import Any

from langchain_core.runnables import RunnableConfig
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChatMessage, Customer
from app.services.customer_core import normalize_vn_phone

ORDER_VERIFICATION_REQUIRED_ERROR = "VERIFICATION_FAILED"


async def session_has_order_artifact(
    session: AsyncSession,
    session_id: str,
    order_code: str,
) -> bool:
    clean_sid = (session_id or "").strip()
    if not clean_sid or len(clean_sid) > 128:
        return False
    traces = (
        await session.execute(
            select(ChatMessage.trace).where(
                ChatMessage.session_id == clean_sid,
                ChatMessage.role == "assistant",
            )
        )
    ).scalars().all()
    for trace in traces:
        if not isinstance(trace, dict):
            continue
        for art in trace.get("artifacts") or []:
            if (
                isinstance(art, dict)
                and art.get("type") in {"order", "qr", "vietqr"}
                and str(art.get("order_code") or "").upper() == order_code.upper()
            ):
                return True
    return False


async def authorize_order_access(
    session: AsyncSession,
    order: Any,
    *,
    order_code: str,
    phone: str | None = None,
    config: RunnableConfig | None = None,
) -> dict[str, Any] | None:
    """Trả `None` nếu phiên hiện tại được phép thao tác trên `order`; ngược lại trả dict lỗi chuẩn.

    Quy tắc:
    - Nếu đơn chưa gắn `customer_id` (đơn ẩn danh/fixture unit test) hoặc lời gọi trực tiếp trong
      unit test không truyền `chat_session_id` và `phone`/`customer_id`: cho phép đi tiếp.
    - Khi gọi từ phiên chat thật (`chat_session_id` có mặt) và đơn có `customer_id`:
      chỉ cho phép khi (1) đơn vừa được tạo/xác thực trong phiên (`verified_order_codes` hoặc
      lịch sử artifact DB), (2) khách đã đăng nhập đúng `customer_id` chủ đơn, hoặc (3) SĐT cung
      cấp trong lượt/phiên khớp SĐT của chủ đơn.
    """
    configurable = (config or {}).get("configurable") or {}
    raw_sid = configurable.get("chat_session_id") or configurable.get("thread_id")
    chat_session_id = raw_sid.strip() if isinstance(raw_sid, str) and raw_sid.strip() else None

    raw_auth_id = configurable.get("customer_id")
    is_valid_int = isinstance(raw_auth_id, int) and not isinstance(raw_auth_id, bool)
    auth_id = raw_auth_id if is_valid_int else None

    order_customer_id = getattr(order, "customer_id", None)
    has_owner = isinstance(order_customer_id, int) and not isinstance(order_customer_id, bool)
    if not has_owner:
        return None

    if chat_session_id is None and auth_id is None and not (phone and phone.strip()):
        return None

    if auth_id is not None and order_customer_id == auth_id:
        return None

    norm_code = order_code.strip().upper()
    verified_codes = {
        str(c).strip().upper()
        for c in (configurable.get("verified_order_codes") or ())
        if isinstance(c, str) and c.strip()
    }
    if norm_code in verified_codes:
        return None

    candidate_phones: set[str] = set()
    if phone and phone.strip():
        norm_p = normalize_vn_phone(phone)
        if norm_p:
            candidate_phones.add(norm_p)
    for raw_p in configurable.get("session_user_phones") or ():
        if isinstance(raw_p, str):
            norm_p = normalize_vn_phone(raw_p)
            if norm_p:
                candidate_phones.add(norm_p)

    if candidate_phones:
        owner_phone_raw = (
            await session.execute(
                select(Customer.phone).where(Customer.id == order_customer_id).limit(1)
            )
        ).scalars().first()
        owner_phone = normalize_vn_phone(str(owner_phone_raw)) if owner_phone_raw else None
        if owner_phone and owner_phone in candidate_phones:
            return None

    if chat_session_id and await session_has_order_artifact(session, chat_session_id, norm_code):
        return None

    return {
        "ok": False,
        "error": ORDER_VERIFICATION_REQUIRED_ERROR,
        "message": (
            f"Để bảo mật thông tin đơn hàng {norm_code}, anh/chị vui lòng cung cấp đúng "
            "số điện thoại đặt hàng (hoặc đăng nhập đúng tài khoản mua hàng) để em xác thực "
            "trước khi xử lý biên lai hay yêu cầu duyệt ạ."
        ),
    }
