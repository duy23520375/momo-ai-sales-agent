import re
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Customer, KBEdge, Order, Product
from app.services.customer_core import normalize_vn_phone
from app.services.pricing_core import (
    INSTALLMENT_MIN_TOTAL,
    VALID_INSTALLMENT_MONTHS,
    ProductLike,
    compute_quote,
)
from app.services.vietqr import build_vietqr_url

ORDER_CODE_RE = re.compile(r"^DH-(\d+)$", re.IGNORECASE)
ORDER_CODE_ADVISORY_LOCK_KEY = 30001

CONFIRMATION_REQUIRED_RESULT: dict[str, Any] = {
    "ok": False,
    "error": "CONFIRMATION_REQUIRED",
    "message": (
        "Cần xác nhận từ khách hàng ở một lượt riêng trước khi chốt đơn. "
        "Hãy tóm tắt đầy đủ sản phẩm, số lượng, tổng tiền, địa chỉ và phương thức "
        "thanh toán để khách xác nhận rồi mới gọi lại với confirmed_by_user=True."
    ),
}

PAYMENT_METHOD_ALIASES: dict[str, str] = {
    "vietqr": "vietqr",
    "qr": "vietqr",
    "bank_transfer": "vietqr",
    "chuyen_khoan": "vietqr",
    "installment": "installment",
    "tra_gop": "installment",
    "cod": "cod",
}

_ERROR_PRIORITY: dict[str, int] = {
    "UNKNOWN_SKU": 1,
    "OUT_OF_STOCK": 2,
    "INSUFFICIENT_STOCK": 3,
    "INSTALLMENT_NOT_ELIGIBLE": 4,
    "INVALID_ORDER": 5,
}


class _OrderRollback(Exception):
    """Internal control-flow exception to guarantee clean transaction rollback."""

    def __init__(self, payload: dict[str, Any], problem_skus: list[str] | None = None) -> None:
        super().__init__(payload.get("error", "ORDER_ROLLBACK"))
        self.payload = payload
        self.problem_skus = problem_skus or []


def normalize_payment_method(payment_method: str) -> str | None:
    key = payment_method.strip().lower().replace(" ", "_")
    return PAYMENT_METHOD_ALIASES.get(key)


def aggregate_order_items(items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate duplicate SKUs while preserving first-seen order."""
    totals: dict[str, int] = {}
    order: list[str] = []
    for raw in items:
        sku = str(raw.get("sku", "")).strip().upper()
        raw_qty = raw.get("qty", 0)
        if isinstance(raw_qty, bool) or not isinstance(raw_qty, int):
            raise ValueError(f"INVALID_ITEM:{sku}")
        if not sku or raw_qty <= 0:
            raise ValueError(f"INVALID_ITEM:{sku}")
        if sku not in totals:
            order.append(sku)
            totals[sku] = raw_qty
        else:
            totals[sku] += raw_qty
    return [{"sku": sku, "qty": totals[sku]} for sku in order]


def next_order_code(existing_codes: Iterable[str]) -> str:
    max_num = 0
    for code in existing_codes:
        m = ORDER_CODE_RE.match(str(code).strip())
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"DH-{max_num + 1:04d}"


async def _find_related_products(
    session: AsyncSession,
    source_skus: list[str],
    exclude_skus: set[str],
    fallback_categories: list[str] | None = None,
    only_in_stock: bool = True,
    limit: int = 3,
) -> list[dict[str, Any]]:
    related: list[dict[str, Any]] = []
    seen: set[str] = set(exclude_skus)

    if source_skus:
        edge_stmt = select(KBEdge).where(
            KBEdge.src_type == "product",
            KBEdge.src_id.in_(source_skus),
            KBEdge.dst_type == "product",
        )
        edges = list((await session.execute(edge_stmt)).scalars().all())
        dst_skus = [e.dst_id for e in edges if e.dst_id not in seen]
        if dst_skus:
            prod_stmt = select(Product).where(Product.sku.in_(dst_skus))
            if only_in_stock:
                prod_stmt = prod_stmt.where(Product.stock > 0)
            prod_stmt = prod_stmt.order_by(Product.sku).limit(limit)
            for prod in (await session.execute(prod_stmt)).scalars().all():
                if prod.sku not in seen:
                    seen.add(prod.sku)
                    related.append(
                        {
                            "sku": prod.sku,
                            "name": prod.name,
                            "price": prod.price,
                            "stock": prod.stock,
                        }
                    )

    if len(related) < limit and fallback_categories:
        cat_stmt = select(Product).where(
            Product.category.in_(fallback_categories),
            Product.sku.notin_(seen),
        )
        if only_in_stock:
            cat_stmt = cat_stmt.where(Product.stock > 0)
        cat_stmt = cat_stmt.order_by(Product.sku).limit(limit - len(related))
        for prod in (await session.execute(cat_stmt)).scalars().all():
            if prod.sku not in seen:
                seen.add(prod.sku)
                related.append(
                    {
                        "sku": prod.sku,
                        "name": prod.name,
                        "price": prod.price,
                        "stock": prod.stock,
                    }
                )

    return related


def _build_quote_error(
    warnings: list[str],
    products_by_sku: dict[str, Product],
) -> tuple[str, str, list[str]]:
    problem_skus: list[str] = []
    details: list[str] = []
    error_codes: list[str] = []

    for w in warnings:
        parts = w.split(":")
        tag = parts[0]
        sku = parts[1] if len(parts) > 1 else ""
        if tag == "UNKNOWN_SKU":
            error_codes.append("UNKNOWN_SKU")
            details.append(f"Mã sản phẩm {sku} không tồn tại trong hệ thống")
        elif tag == "OUT_OF_STOCK":
            error_codes.append("OUT_OF_STOCK")
            problem_skus.append(sku)
            prod = products_by_sku.get(sku)
            label = f"{prod.name} ({sku})" if prod else sku
            details.append(f"{label} hiện đã hết hàng")
        elif tag == "INSUFFICIENT_STOCK":
            error_codes.append("INSUFFICIENT_STOCK")
            problem_skus.append(sku)
            prod = products_by_sku.get(sku)
            label = f"{prod.name} ({sku})" if prod else sku
            avail = prod.stock if prod else 0
            details.append(f"{label} chỉ còn {avail} sản phẩm trong kho")
        elif tag == "INSTALLMENT_NOT_ELIGIBLE":
            error_codes.append("INSTALLMENT_NOT_ELIGIBLE")
            details.append(
                f"Trả góp 0% chỉ áp dụng cho đơn từ {INSTALLMENT_MIN_TOTAL:,}đ ".replace(",", ".")
                + "với kỳ hạn 3 hoặc 6 tháng"
            )
        else:
            error_codes.append("INVALID_ORDER")
            details.append(w)

    error_code = (
        min(error_codes, key=lambda code: _ERROR_PRIORITY.get(code, 99))
        if error_codes
        else "INVALID_ORDER"
    )
    message = "; ".join(details) + "." if details else "Không thể tạo đơn hàng do lỗi dữ liệu."
    return error_code, message, problem_skus


async def create_order_in_session(
    session: AsyncSession,
    *,
    name: str,
    phone: str,
    address: str,
    items: list[dict[str, Any]],
    payment_method: str,
    installment_months: int | None,
    confirmed_by_user: bool,
) -> dict[str, Any]:
    if not confirmed_by_user:
        return dict(CONFIRMATION_REQUIRED_RESULT)

    clean_name = name.strip()
    raw_phone = phone.strip()
    clean_address = address.strip()
    if not clean_name or not raw_phone or not clean_address:
        return {
            "ok": False,
            "error": "MISSING_CUSTOMER_INFO",
            "message": "Thiếu thông tin họ tên, số điện thoại hoặc địa chỉ giao hàng.",
        }

    clean_phone = normalize_vn_phone(raw_phone)
    if clean_phone is None:
        return {
            "ok": False,
            "error": "INVALID_PHONE",
            "message": "Số điện thoại chưa đúng định dạng 10 số Việt Nam (vd 0901234567).",
        }

    method = normalize_payment_method(payment_method)
    if method is None:
        return {
            "ok": False,
            "error": "INVALID_PAYMENT_METHOD",
            "message": "Phương thức thanh toán chưa hỗ trợ (chọn vietqr, installment hoặc cod).",
        }

    effective_installment_months = installment_months if method == "installment" else None
    if method == "installment" and effective_installment_months not in VALID_INSTALLMENT_MONTHS:
        return {
            "ok": False,
            "error": "INSTALLMENT_NOT_ELIGIBLE",
            "message": "Thanh toán trả góp 0% cần chọn kỳ hạn 3 hoặc 6 tháng.",
        }

    try:
        normalized_items = aggregate_order_items(items)
    except ValueError:
        return {
            "ok": False,
            "error": "INVALID_ITEMS",
            "message": "Danh sách sản phẩm chưa hợp lệ (cần mã SKU và số lượng nguyên dương).",
        }

    if not normalized_items:
        return {
            "ok": False,
            "error": "INVALID_ITEMS",
            "message": "Đơn hàng phải có ít nhất 1 sản phẩm.",
        }

    sorted_skus = sorted(item["sku"] for item in normalized_items)
    requested_sku_set = set(sorted_skus)
    fallback_categories: list[str] = []

    try:
        async with session.begin():
            # Lock product rows in deterministic SKU order to prevent deadlocks.
            prod_stmt = (
                select(Product)
                .where(Product.sku.in_(sorted_skus))
                .order_by(Product.sku)
                .with_for_update()
            )
            locked_products = list((await session.execute(prod_stmt)).scalars().all())
            products_by_sku = {p.sku: p for p in locked_products}

            products_map = {
                p.sku: ProductLike(
                    sku=p.sku,
                    name=p.name,
                    price=p.price,
                    stock=p.stock,
                    wholesale_min_qty=p.wholesale_min_qty,
                    wholesale_discount_pct=p.wholesale_discount_pct,
                )
                for p in locked_products
            }

            quote = compute_quote(
                products_map,
                normalized_items,
                installment_months=effective_installment_months,
            )

            if quote["warnings"] or not quote["lines"]:
                error_code, message, problem_skus = _build_quote_error(
                    quote["warnings"], products_by_sku
                )
                fallback_categories = sorted(
                    {
                        products_by_sku[sku].category
                        for sku in problem_skus
                        if sku in products_by_sku
                    }
                )
                raise _OrderRollback(
                    payload={
                        "ok": False,
                        "error": error_code,
                        "message": message,
                        "warnings": quote["warnings"],
                    },
                    problem_skus=problem_skus,
                )

            # Atomic stock deduction on locked rows.
            for line in quote["lines"]:
                products_by_sku[line["sku"]].stock -= int(line["qty"])

            # Find or create Customer by phone so contact info is persisted for delivery/care.
            cust_stmt = select(Customer).where(Customer.phone == clean_phone).limit(1)
            customer = (await session.execute(cust_stmt)).scalars().first()
            if customer is None:
                customer = Customer(
                    name=clean_name,
                    phone=clean_phone,
                    customer_type="retail",
                    profile={},
                )
                session.add(customer)
                await session.flush()

            # Serialize sequential DH-xxxx code generation on PostgreSQL.
            bind = getattr(session, "bind", None)
            dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
            if dialect_name == "postgresql":
                await session.execute(
                    text("SELECT pg_advisory_xact_lock(:key)"),
                    {"key": ORDER_CODE_ADVISORY_LOCK_KEY},
                )

            recent_codes_stmt = select(Order.order_code).order_by(Order.id.desc()).limit(50)
            existing_codes = list((await session.execute(recent_codes_stmt)).scalars().all())
            order_code = next_order_code(existing_codes)

            order = Order(
                order_code=order_code,
                customer_id=customer.id,
                items=quote["lines"],
                subtotal=quote["subtotal"],
                discount=quote["discount"],
                total=quote["total"],
                payment_method=method,
                installment_months=effective_installment_months if quote["installment"] else None,
                payment_status="pending",
                order_status="created",
                shipping_address=clean_address,
            )
            session.add(order)
            await session.flush()

    except _OrderRollback as abort:
        related_alternatives = await _find_related_products(
            session,
            source_skus=abort.problem_skus,
            exclude_skus=requested_sku_set,
            fallback_categories=fallback_categories,
            only_in_stock=True,
            limit=3,
        )
        payload = dict(abort.payload)
        if related_alternatives:
            payload["related"] = related_alternatives
        return payload

    # Fetch 1-hop cross-sell accessories after commit (locks already released).
    related_accessories = await _find_related_products(
        session,
        source_skus=sorted_skus,
        exclude_skus=requested_sku_set,
        only_in_stock=True,
        limit=2,
    )

    vietqr_url: str | None = None
    artifact: dict[str, Any] | None = None
    if method != "cod":
        vietqr_url = build_vietqr_url(
            amount=quote["total"],
            add_info=order_code,
            bank_id=settings.shop_bank_id,
            account_no=settings.shop_account_no,
            account_name=settings.shop_account_name,
        )
        artifact = {
            "type": "qr",
            "order_code": order_code,
            "amount": quote["total"],
            "url": vietqr_url,
        }

    result: dict[str, Any] = {
        "ok": True,
        "order_code": order_code,
        "customer_name": clean_name,
        "phone": clean_phone,
        "shipping_address": clean_address,
        "items": quote["lines"],
        "subtotal": quote["subtotal"],
        "discount": quote["discount"],
        "total": quote["total"],
        "amount": quote["total"],
        "payment_method": method,
        "installment": quote["installment"],
        "payment_status": "pending",
        "order_status": "created",
        "vietqr_url": vietqr_url,
        "related": related_accessories,
    }
    if artifact is not None:
        result["artifact"] = artifact
    return result
