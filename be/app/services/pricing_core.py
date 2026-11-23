from dataclasses import dataclass
from decimal import ROUND_HALF_UP, ROUND_UP, Decimal
from typing import Any

INSTALLMENT_MIN_TOTAL = 1_500_000
VALID_INSTALLMENT_MONTHS = {3, 6}


@dataclass(frozen=True)
class ProductLike:
    sku: str
    name: str
    price: int
    stock: int
    wholesale_min_qty: int = 10
    wholesale_discount_pct: int = 5


def compute_quote(
    products: dict[str, ProductLike],
    items: list[dict[str, Any]],
    installment_months: int | None = None,
) -> dict[str, Any]:
    lines: list[dict[str, Any]] = []
    warnings: list[str] = []
    subtotal_dec = Decimal("0")
    total_qty = 0
    matched_products: list[ProductLike] = []

    for item in items:
        sku = str(item.get("sku", "")).strip()
        qty = int(item.get("qty", 0))
        if not sku or qty <= 0:
            warnings.append(f"INVALID_ITEM:{sku}")
            continue

        product = products.get(sku)
        if product is None:
            warnings.append(f"UNKNOWN_SKU:{sku}")
            continue

        if product.stock <= 0:
            warnings.append(f"OUT_OF_STOCK:{sku}")
            continue

        if qty > product.stock:
            warnings.append(f"INSUFFICIENT_STOCK:{sku}:available={product.stock}")
            continue

        unit_price = Decimal(product.price)
        line_total = unit_price * Decimal(qty)
        subtotal_dec += line_total
        total_qty += qty
        matched_products.append(product)
        lines.append(
            {
                "sku": product.sku,
                "name": product.name,
                "qty": qty,
                "unit_price": int(unit_price),
                "line_total": int(line_total),
            }
        )

    discount_dec = Decimal("0")
    if matched_products and total_qty > 0:
        min_wholesale_qty = min(p.wholesale_min_qty for p in matched_products)
        if total_qty >= min_wholesale_qty:
            pct = min(p.wholesale_discount_pct for p in matched_products)
            if pct > 0:
                discount_dec = (subtotal_dec * Decimal(pct) / Decimal("100")).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                )

    total_dec = max(Decimal("0"), subtotal_dec - discount_dec)
    subtotal_int = int(subtotal_dec)
    discount_int = int(discount_dec)
    total_int = int(total_dec)

    installment: dict[str, int] | None = None
    if installment_months is not None:
        if installment_months not in VALID_INSTALLMENT_MONTHS:
            warnings.append(f"INSTALLMENT_NOT_ELIGIBLE:months={installment_months}")
        elif total_int < INSTALLMENT_MIN_TOTAL:
            warnings.append("INSTALLMENT_NOT_ELIGIBLE:min_total=1500000")
        else:
            monthly = int(
                (total_dec / Decimal(installment_months)).quantize(
                    Decimal("1"), rounding=ROUND_UP
                )
            )
            installment = {"months": installment_months, "monthly": monthly}

    return {
        "type": "quote",
        "lines": lines,
        "subtotal": subtotal_int,
        "discount": discount_int,
        "total": total_int,
        "installment": installment,
        "warnings": warnings,
    }
