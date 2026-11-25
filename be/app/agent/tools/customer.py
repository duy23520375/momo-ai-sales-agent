import logging
from typing import Any

from langchain_core.tools import tool
from sqlalchemy import func, literal_column, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.db import SessionLocal
from app.models import Customer, Order
from app.services.customer_core import DEFAULT_CUSTOMER_NAME, prepare_customer_upsert

logger = logging.getLogger(__name__)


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

        update_set: dict[str, Any] = {}
        if data.name is not None:
            update_set["name"] = data.name
        if data.email is not None:
            update_set["email"] = data.email
        if data.customer_type is not None:
            update_set["customer_type"] = data.customer_type
        if data.profile_patch:
            update_set["profile"] = Customer.profile.op("||")(insert_stmt.excluded.profile)
        if not update_set:
            update_set["phone"] = Customer.phone

        stmt = insert_stmt.on_conflict_do_update(
            index_elements=[Customer.phone], set_=update_set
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
                row = (await session.execute(stmt)).mappings().one()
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
        customer_data = {
            "id": row["id"],
            "name": row["name"],
            "phone": row["phone"],
            "email": row["email"],
            "customer_type": row["customer_type"],
            "profile": row["profile"] or {},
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
