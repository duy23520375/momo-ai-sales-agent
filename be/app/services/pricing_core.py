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
    *,
    approved_discount_pct: int | None = None,
) -> dict[str, Any]:
    products_lookup = {k.strip().upper(): v for k, v in products.items()}
    lines: list[dict[str, Any]] = []
    warnings: list[str] = []
    subtotal_dec = Decimal("0")
    total_qty = 0
    matched_products: list[ProductLike] = []

    sku_totals: dict[str, int] = {}
    ordered_skus: list[str] = []
    for item in items:
        sku = str(item.get("sku", "")).strip().upper()
        raw_qty = item.get("qty", 0)
        if isinstance(raw_qty, bool) or not isinstance(raw_qty, int):
            warnings.append(f"INVALID_ITEM:{sku}")
            continue
        if not sku or raw_qty <= 0:
            warnings.append(f"INVALID_ITEM:{sku}")
            continue
        if sku not in sku_totals:
            ordered_skus.append(sku)
            sku_totals[sku] = raw_qty
        else:
            sku_totals[sku] += raw_qty

    for sku in ordered_skus:
        qty = sku_totals[sku]
        product = products_lookup.get(sku)
        if product is None:
            warnings.append(f"UNKNOWN_SKU:{sku}")
            continue

        if product.stock <= 0:
            warnings.append(f"OUT_OF_STOCK:{product.sku}")
            continue

        if qty > product.stock:
            warnings.append(f"INSUFFICIENT_STOCK:{product.sku}:available={product.stock}")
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
    pct = approved_discount_pct
    if pct is None and matched_products and total_qty > 0:
        min_wholesale_qty = min(p.wholesale_min_qty for p in matched_products)
        if total_qty >= min_wholesale_qty:
            pct = min(p.wholesale_discount_pct for p in matched_products)
    if pct is not None and pct > 0:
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
            installment = {
                "months": installment_months,
                "monthly": monthly,
                "final_monthly": total_int - monthly * (installment_months - 1),
            }

    return {
        "type": "quote",
        "lines": lines,
        "subtotal": subtotal_int,
        "discount": discount_int,
        "total": total_int,
        "installment": installment,
        "warnings": warnings,
    }
