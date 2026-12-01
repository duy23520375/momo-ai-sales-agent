import logging
from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from sqlalchemy import case, func, literal_column, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.db import SessionLocal
from app.models import Customer, Order
from app.services.customer_core import DEFAULT_CUSTOMER_NAME, prepare_customer_upsert

logger = logging.getLogger(__name__)

ACCOUNT_PROTECTED_RESULT: dict[str, Any] = {
    "ok": False,
    "error": "ACCOUNT_PROTECTED",
    "message": (
        "Số điện thoại này đã có tài khoản TechDesk. Anh/chị đăng nhập tài khoản đó để em dùng "
        "và cập nhật hồ sơ nhé; trong lúc chưa đăng nhập em vẫn tư vấn bình thường ạ."
    ),
}


def _authenticated_customer_id(config: RunnableConfig | None) -> int | None:
    """customer_id do API đặt sau khi xác thực token (không bao giờ lấy từ nội dung chat)."""
    raw = ((config or {}).get("configurable") or {}).get("customer_id")
    return raw if isinstance(raw, int) and not isinstance(raw, bool) else None


@tool
async def save_customer_profile(
    name: str | None = None,
    phone: str | None = None,
    device: str | None = None,
    budget: int | None = None,
    customer_type: str | None = None,
    email: str | None = None,
    company: str | None = None,
    tax_id: str | None = None,
    address: str | None = None,
    notes: str | None = None,
    *,
    config: RunnableConfig,
) -> dict[str, Any]:
    """Lưu hồ sơ khách hàng và nhận diện khách quen qua số điện thoại.
    Gọi khi khách cung cấp SĐT (kèm tên, thiết bị, ngân sách, công ty, mã số thuế,
    địa chỉ hoặc ghi chú) để bỏ qua khảo sát lặp và cá nhân hóa tư vấn.
    """
    try:
        data, err = prepare_customer_upsert(
            phone=phone,
            name=name,
            device=device,
            budget=budget,
            customer_type=customer_type,
            email=email,
            company=company,
            tax_id=tax_id,
            address=address,
            notes=notes,
        )
        if err is not None or data is None:
            return err or {
                "ok": False,
                "error": "INVALID_INPUT",
                "message": "Thông tin khách hàng chưa hợp lệ.",
            }

        insert_stmt = pg_insert(Customer).values(
            name=data.name or DEFAULT_CUSTOMER_NAME,
            phone=data.phone,
            email=data.email,
            customer_type=data.customer_type or "retail",
            profile=dict(data.profile_patch),
        )

        auth_id = _authenticated_customer_id(config)
        raw_sid = ((config or {}).get("configurable") or {}).get("chat_session_id")
        in_chat_session = isinstance(raw_sid, str) and bool(raw_sid.strip())

        update_set: dict[str, Any] = {}
        if data.name is not None:
            if auth_id is not None:
                update_set["name"] = data.name
            else:
                update_set["name"] = case(
                    (Customer.name == DEFAULT_CUSTOMER_NAME, data.name),
                    else_=Customer.name,
                )
        if data.email is not None:
            if auth_id is not None:
                update_set["email"] = data.email
            else:
                update_set["email"] = func.coalesce(Customer.email, insert_stmt.excluded.email)
        if data.customer_type is not None and auth_id is not None:
            update_set["customer_type"] = data.customer_type
        if data.profile_patch:
            if auth_id is not None:
                update_set["profile"] = Customer.profile.op("||")(insert_stmt.excluded.profile)
            else:
                # Phiên ẩn danh không được ghi đè trường nhạy cảm đã tồn tại của khách cũ.
                update_set["profile"] = insert_stmt.excluded.profile.op("||")(Customer.profile)
        if not update_set:
            update_set["phone"] = Customer.phone

        # Hồ sơ đã có mật khẩu chỉ được chính chủ (đã đăng nhập) ghi/đọc; đồng thời phiên đã đăng
        # nhập không được dùng SĐT của người khác để ghi đè/đọc hồ sơ khách khác (chống IDOR).
        writable = (
            Customer.password_hash.is_(None)
            if auth_id is None
            else (Customer.id == auth_id)
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=[Customer.phone], set_=update_set, where=writable
        ).returning(
            Customer.id,
            Customer.name,
            Customer.phone,
            Customer.email,
            Customer.customer_type,
            Customer.profile,
            (literal_column("xmax") == 0).label("is_new"),
        )

        async with SessionLocal() as session:
            async with session.begin():
                row = (await session.execute(stmt)).mappings().first()
                if row is None:
                    # Trùng SĐT của tài khoản khác: không ghi, không trả PII hay mã đơn.
                    return dict(ACCOUNT_PROTECTED_RESULT)
                past_order_count = int(
                    await session.scalar(
                        select(func.count(Order.id)).where(Order.customer_id == row["id"])
                    )
                    or 0
                )
                recent_order: dict[str, Any] | None = None
                if past_order_count > 0:
                    latest_order = (
                        await session.execute(
                            select(Order)
                            .where(Order.customer_id == row["id"])
                            .order_by(Order.id.desc())
                            .limit(1)
                        )
                    ).scalars().first()
                    if latest_order is not None:
                        recent_order = {
                            "order_code": latest_order.order_code,
                            "total": int(latest_order.total),
                            "order_status": latest_order.order_status,
                            "payment_status": latest_order.payment_status,
                        }

        is_returning = not bool(row["is_new"])
        raw_profile = dict(row["profile"] or {})
        out_email = row["email"]
        if auth_id is None and is_returning:
            # Phiên ẩn danh tra cứu khách vãng lai cũ: tuyệt đối không lộ địa chỉ, MST, email cũ
            # (kể cả khi kẻ hỏi truyền giá trị mồi để kích COALESCE/JSONB merge) hay mã đơn cũ.
            for sensitive_key in ("address", "tax_id"):
                if (
                    sensitive_key not in data.profile_patch
                    or raw_profile.get(sensitive_key) != data.profile_patch[sensitive_key]
                ):
                    raw_profile.pop(sensitive_key, None)
            if in_chat_session:
                if data.email is None or out_email != data.email:
                    out_email = None
                recent_order = None
        customer_data = {
            "id": row["id"],
            "name": row["name"],
            "phone": row["phone"],
            "email": out_email,
            "customer_type": row["customer_type"],
            "profile": raw_profile,
        }
    except Exception:
        logger.exception("Failed to upsert customer profile")
        return {
            "ok": False,
            "error": "DB_ERROR",
            "message": "Không thể lưu hồ sơ khách hàng lúc này, anh/chị vui lòng thử lại sau ạ.",
        }

    return {
        "ok": True,
        "returning": is_returning,
        "customer": customer_data,
        "past_order_count": past_order_count,
        "recent_order": recent_order,
        "message": (
            f"Đã nhận diện khách quen {customer_data['name']} ({customer_data['phone']}) "
            "và cập nhật hồ sơ."
            if is_returning
            else (
                f"Đã lưu hồ sơ khách hàng mới {customer_data['name']} "
                f"({customer_data['phone']})."
            )
        ),
    }
