"""Trợ lý số liệu cho Chủ shop: hiểu câu hỏi tiếng Việt và tính thống kê bán hàng tại Backend.

Mọi con số (doanh thu, số lượng, giá trị tồn) đều tính bằng số nguyên VND từ bảng orders /
products; không có LLM nào cộng trừ hay ước lượng số liệu.
"""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, Literal

VN_TZ = timezone(timedelta(hours=7))
Period = Literal["day", "week", "month", "quarter", "year"]
Intent = Literal["revenue", "top_selling", "overstock", "low_stock", "overview", "help"]
EXCLUDED_ORDER_STATUSES = {"cancelled", "refund_approved"}
LOW_STOCK_THRESHOLD = 5
OVERSTOCK_LOOKBACK_DAYS = 30
DEFAULT_LIMIT = 5
MAX_LIMIT = 20

SUGGESTIONS = [
    "Doanh thu tuần này",
    "Doanh thu tháng này so với tháng trước",
    "Doanh thu quý này",
    "Doanh thu năm nay",
    "Top 5 sản phẩm bán chạy tháng này",
    "Sản phẩm nào tồn kho nhiều?",
    "Sản phẩm nào sắp hết hàng?",
    "Tổng quan tuần này",
]


@dataclass(frozen=True)
class AdminQuery:
    intent: Intent
    period: Period = "month"
    offset: int = 0
    limit: int = DEFAULT_LIMIT


@dataclass
class AdminAnswer:
    intent: Intent
    answer: str
    period: Period | None = None
    period_label: str | None = None
    metrics: list[dict[str, Any]] = field(default_factory=list)
    table: dict[str, Any] | None = None
    series: list[dict[str, Any]] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=lambda: list(SUGGESTIONS))


def _fold(text: str) -> str:
    lowered = text.strip().lower().replace("đ", "d")
    decomposed = unicodedata.normalize("NFD", lowered)
    return " ".join(
        "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn").split()
    )


def _has(folded: str, *patterns: str) -> bool:
    return any(re.search(rf"\b{p}\b", folded) for p in patterns)


def parse_admin_question(text: str) -> AdminQuery:
    """Nhận diện ý định + kỳ thống kê từ câu hỏi tự nhiên của Chủ shop."""
    q = _fold(text)
    if not q:
        return AdminQuery(intent="help")

    if _has(
        q,
        r"ban chay",
        r"chay nhat",
        r"ban nhieu",
        r"ban duoc nhieu",
        r"top",
        r"hot",
        r"(?:doanh so|doanh thu)\s+(?:tung\s+|cac\s+|theo\s+)?(?:san pham|mat hang|sp|sku)",
    ):
        intent: Intent = "top_selling"
    elif _has(q, r"sap het", r"het hang", r"it hang", r"can nhap", r"nhap them", r"thieu hang"):
        intent = "low_stock"
    elif _has(
        q, r"ton kho", r"ton nhieu", r"hang ton", r"ton dong", r"ban cham", r"hang e", r"ban e"
    ):
        intent = "overstock"
    elif _has(q, r"doanh thu", r"doanh so", r"thu duoc", r"bao nhieu tien", r"revenue"):
        intent = "revenue"
    elif _has(q, r"tong quan", r"bao cao", r"tinh hinh", r"tong ket", r"thong ke"):
        intent = "overview"
    else:
        return AdminQuery(intent="help")

    period: Period = "month"
    if _has(q, r"hom nay", r"trong ngay", r"hom qua"):
        period = "day"
    elif _has(q, r"tuan"):
        period = "week"
    elif _has(q, r"quy"):
        period = "quarter"
    elif _has(q, r"nam") and not _has(q, r"viet nam"):
        period = "year"
    elif _has(q, r"thang"):
        period = "month"

    # The first mention of the period decides it: "quý này so với quý trước" asks about this
    # quarter (the comparison with the previous one is always included).
    period_word = {"day": r"hom", "week": r"tuan", "month": r"thang", "quarter": r"quy",
                   "year": r"nam"}[period]
    first = re.search(rf"\b{period_word}\s+(nay|qua|truoc|vua roi|ngoai)", q)
    offset = -1 if first and first.group(1) in {"qua", "truoc", "vua roi", "ngoai"} else 0
    if period == "day" and not first and _has(q, r"hom qua"):
        offset = -1
    limit_match = re.search(r"\btop\s*(\d{1,2})\b|\b(\d{1,2})\s*(?:san pham|mon|sp|ma)\b", q)
    limit = DEFAULT_LIMIT
    if limit_match:
        limit = max(1, min(MAX_LIMIT, int(limit_match.group(1) or limit_match.group(2))))
    return AdminQuery(intent=intent, period=period, offset=offset, limit=limit)


def period_range(period: Period, now: datetime, offset: int = 0) -> tuple[datetime, datetime, str]:
    """[start, end) theo giờ Việt Nam cho kỳ hiện tại (offset=0) hoặc kỳ trước (offset=-1)."""
    local = now.astimezone(VN_TZ)
    day_start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "day":
        start = day_start + timedelta(days=offset)
        end = start + timedelta(days=1)
        label = f"Ngày {start:%d/%m/%Y}"
    elif period == "week":
        start = day_start - timedelta(days=local.weekday()) + timedelta(weeks=offset)
        end = start + timedelta(days=7)
        label = f"Tuần {start:%d/%m} – {end - timedelta(days=1):%d/%m/%Y}"
    elif period == "month":
        month_index = local.year * 12 + local.month - 1 + offset
        start = day_start.replace(year=month_index // 12, month=month_index % 12 + 1, day=1)
        next_index = month_index + 1
        end = start.replace(year=next_index // 12, month=next_index % 12 + 1)
        label = f"Tháng {start:%m/%Y}"
    elif period == "quarter":
        quarter_index = local.year * 4 + (local.month - 1) // 3 + offset
        start = day_start.replace(year=quarter_index // 4, month=quarter_index % 4 * 3 + 1, day=1)
        next_index = quarter_index + 1
        end = start.replace(year=next_index // 4, month=next_index % 4 * 3 + 1)
        label = f"Quý {quarter_index % 4 + 1}/{start.year}"
    else:
        start = day_start.replace(year=local.year + offset, month=1, day=1)
        end = start.replace(year=start.year + 1)
        label = f"Năm {start.year}"
    return start, end, label


def _created_at(order: Any) -> datetime | None:
    value = getattr(order, "created_at", None)
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _is_revenue_order(order: Any) -> bool:
    return (
        str(getattr(order, "payment_status", "")) == "paid"
        and str(getattr(order, "order_status", "")) not in EXCLUDED_ORDER_STATUSES
    )


def _orders_in(orders: Iterable[Any], start: datetime, end: datetime) -> list[Any]:
    picked = []
    for order in orders:
        created = _created_at(order)
        if created is not None and start <= created < end and _is_revenue_order(order):
            picked.append(order)
    return picked


def _vnd(amount: int) -> str:
    return f"{int(amount):,}₫".replace(",", ".")


def _change_pct(current: int, previous: int) -> float | None:
    if previous <= 0:
        return None
    return round((current - previous) * 100 / previous, 1)


_PREVIOUS_NAME = {
    "day": "hôm trước", "week": "tuần trước", "month": "tháng trước",
    "quarter": "quý trước", "year": "năm trước",
}


def _change_text(change: float | None, previous_name: str) -> str:
    if change is None:
        return f"chưa có doanh thu {previous_name} để so sánh"
    if change == 0:
        return f"bằng {previous_name}"
    verb = "tăng" if change > 0 else "giảm"
    pct = f"{abs(change):.1f}".replace(".", ",")
    return f"{verb} {pct}% so với {previous_name}"


def _series(period: Period, start: datetime, end: datetime, orders: list[Any]) -> list[dict]:
    """Doanh thu theo ngày (tuần/tháng) hoặc theo tháng (quý/năm) để vẽ biểu đồ cột."""
    buckets: dict[str, int] = {}
    if period == "day":
        return []
    if period in {"week", "month"}:
        cursor = start
        while cursor < end:
            buckets[f"{cursor:%d/%m}"] = 0
            cursor += timedelta(days=1)
        key_of = lambda dt: f"{dt.astimezone(VN_TZ):%d/%m}"  # noqa: E731
    else:
        cursor = start
        while cursor < end:
            buckets[f"T{cursor.month}"] = 0
            month_index = cursor.year * 12 + cursor.month
            cursor = cursor.replace(year=month_index // 12, month=month_index % 12 + 1)
        key_of = lambda dt: f"T{dt.astimezone(VN_TZ).month}"  # noqa: E731
    for order in orders:
        key = key_of(_created_at(order))
        if key in buckets:
            buckets[key] += int(order.total)
    return [{"label": label, "value": value} for label, value in buckets.items()]


def _sales_by_sku(orders: Iterable[Any]) -> dict[str, dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = {}
    for order in orders:
        for item in getattr(order, "items", None) or []:
            if not isinstance(item, dict):
                continue
            sku = str(item.get("sku") or "").strip().upper()
            qty = item.get("qty")
            line_total = item.get("line_total")
            if not sku or type(qty) is not int or qty <= 0:
                continue
            entry = stats.setdefault(
                sku, {"sku": sku, "name": str(item.get("name") or sku), "qty": 0, "revenue": 0}
            )
            entry["qty"] += qty
            entry["revenue"] += line_total if type(line_total) is int else 0
    return stats


def answer_revenue(
    orders: list[Any], query: AdminQuery, now: datetime
) -> AdminAnswer:
    start, end, label = period_range(query.period, now, query.offset)
    prev_start, prev_end, prev_label = period_range(query.period, now, query.offset - 1)
    current = _orders_in(orders, start, end)
    previous = _orders_in(orders, prev_start, prev_end)
    revenue = sum(int(o.total) for o in current)
    prev_revenue = sum(int(o.total) for o in previous)
    count = len(current)
    avg = revenue // count if count else 0
    discount = sum(int(o.discount) for o in current)
    change = _change_pct(revenue, prev_revenue)
    prev_name = f"kỳ liền trước ({prev_label})" if query.offset else _PREVIOUS_NAME[query.period]
    if count:
        text = (
            f"Doanh thu {label.lower()} đạt **{_vnd(revenue)}** từ {count} đơn đã thanh toán "
            f"(giá trị trung bình {_vnd(avg)}/đơn), {_change_text(change, prev_name)}."
        )
    else:
        text = f"{label} chưa có đơn nào đã thanh toán."
    return AdminAnswer(
        intent="revenue",
        answer=text,
        period=query.period,
        period_label=label,
        metrics=[
            {"label": "Doanh thu", "value": revenue, "unit": "vnd", "change_pct": change},
            {"label": "Đơn đã thanh toán", "value": count, "unit": "count"},
            {"label": "Giá trị TB/đơn", "value": avg, "unit": "vnd"},
            {"label": "Đã chiết khấu", "value": discount, "unit": "vnd"},
            {"label": f"Kỳ trước · {prev_label}", "value": prev_revenue, "unit": "vnd"},
        ],
        series=_series(query.period, start, end, current),
    )


def answer_top_selling(orders: list[Any], query: AdminQuery, now: datetime) -> AdminAnswer:
    start, end, label = period_range(query.period, now, query.offset)
    ranked = sorted(
        _sales_by_sku(_orders_in(orders, start, end)).values(),
        key=lambda e: (-e["qty"], -e["revenue"], e["sku"]),
    )[: query.limit]
    if not ranked:
        return AdminAnswer(
            intent="top_selling", answer=f"{label} chưa có sản phẩm nào được bán.",
            period=query.period, period_label=label,
        )
    best = ranked[0]
    text = (
        f"Top {len(ranked)} sản phẩm bán chạy {label.lower()}: dẫn đầu là **{best['name']}** "
        f"({best['sku']}) với {best['qty']} sản phẩm, mang về {_vnd(best['revenue'])}."
    )
    return AdminAnswer(
        intent="top_selling",
        answer=text,
        period=query.period,
        period_label=label,
        table={
            "columns": ["#", "SKU", "Sản phẩm", "Đã bán", "Doanh thu"],
            "rows": [
                [idx, e["sku"], e["name"], e["qty"], _vnd(e["revenue"])]
                for idx, e in enumerate(ranked, start=1)
            ],
        },
        series=[{"label": e["sku"], "value": e["qty"]} for e in ranked],
    )


def answer_stock(
    products: list[Any], orders: list[Any], query: AdminQuery, now: datetime
) -> AdminAnswer:
    sold = _sales_by_sku(
        _orders_in(orders, now - timedelta(days=OVERSTOCK_LOOKBACK_DAYS), now + timedelta(days=1))
    )
    rows = []
    for p in products:
        sku = str(p.sku).upper()
        stock = int(p.stock)
        rows.append({
            "sku": sku, "name": str(p.name), "stock": stock,
            "sold": int(sold.get(sku, {}).get("qty", 0)),
            "value": stock * int(p.price),
        })
    if query.intent == "low_stock":
        picked = sorted(
            (r for r in rows if r["stock"] <= LOW_STOCK_THRESHOLD),
            key=lambda r: (r["stock"], -r["sold"], r["sku"]),
        )[: query.limit]
        out_count = sum(1 for r in rows if r["stock"] <= 0)
        text = (
            f"Có {sum(1 for r in rows if r['stock'] <= LOW_STOCK_THRESHOLD)} mã còn từ "
            f"{LOW_STOCK_THRESHOLD} sản phẩm trở xuống, trong đó {out_count} mã đã hết hàng. "
            "Nên ưu tiên nhập các mã bán được nhiều trong 30 ngày qua."
            if picked
            else "Kho đang ổn: chưa có mã nào sắp hết hàng."
        )
        label = f"Còn ≤ {LOW_STOCK_THRESHOLD} sản phẩm"
    else:
        picked = sorted(rows, key=lambda r: (-r["stock"], r["sold"], r["sku"]))[: query.limit]
        total_value = sum(r["value"] for r in rows)
        top = picked[0] if picked else None
        text = (
            f"Tồn kho nhiều nhất là **{top['name']}** ({top['sku']}) với {top['stock']} sản "
            f"phẩm, bán {top['sold']} trong 30 ngày qua. Tổng giá trị hàng tồn theo giá bán "
            f"là {_vnd(total_value)}."
            if top
            else "Chưa có dữ liệu tồn kho."
        )
        label = "Tồn kho hiện tại · bán 30 ngày qua"
    return AdminAnswer(
        intent=query.intent,
        answer=text,
        period_label=label,
        table={
            "columns": ["SKU", "Sản phẩm", "Tồn kho", "Bán 30 ngày", "Giá trị tồn"],
            "rows": [
                [r["sku"], r["name"], r["stock"], r["sold"], _vnd(r["value"])] for r in picked
            ],
        },
        series=[{"label": r["sku"], "value": r["stock"]} for r in picked],
    )


def answer_question(
    text: str, *, orders: list[Any], products: list[Any], now: datetime | None = None
) -> AdminAnswer:
    moment = now or datetime.now(UTC)
    query = parse_admin_question(text)
    if query.intent == "revenue":
        return answer_revenue(orders, query, moment)
    if query.intent == "top_selling":
        return answer_top_selling(orders, query, moment)
    if query.intent in {"overstock", "low_stock"}:
        return answer_stock(products, orders, query, moment)
    if query.intent == "overview":
        revenue = answer_revenue(orders, query, moment)
        top = answer_top_selling(orders, AdminQuery("top_selling", query.period, query.offset, 3),
                                 moment)
        low = answer_stock(products, orders, AdminQuery("low_stock", limit=3), moment)
        return AdminAnswer(
            intent="overview",
            answer=f"{revenue.answer}\n\n{top.answer}\n\n{low.answer}",
            period=query.period,
            period_label=revenue.period_label,
            metrics=revenue.metrics,
            table=top.table,
            series=revenue.series,
        )
    return AdminAnswer(
        intent="help",
        answer=(
            "Em là trợ lý số liệu của shop. Anh/chị có thể hỏi doanh thu theo ngày, tuần, tháng, "
            "quý, năm (kèm so sánh kỳ trước), sản phẩm bán chạy, hàng tồn kho nhiều hoặc mã sắp "
            "hết hàng. Ví dụ: \"Doanh thu quý này\" hay \"Top 5 bán chạy tháng trước\"."
        ),
    )
