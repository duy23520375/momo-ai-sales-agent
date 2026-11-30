from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from app.services.admin_analytics import (
    VN_TZ,
    answer_question,
    parse_admin_question,
    period_range,
)

# Thứ Bảy 28/11/2026, 10:00 giờ Việt Nam (quý 4).
NOW = datetime(2026, 11, 28, 10, 0, tzinfo=VN_TZ)


def _order(days_ago: float, items: list[tuple[str, int, int]], **kw: Any) -> SimpleNamespace:
    lines = [
        {"sku": sku, "name": f"Tên {sku}", "qty": qty, "unit_price": price,
         "line_total": price * qty}
        for sku, qty, price in items
    ]
    subtotal = sum(line["line_total"] for line in lines)
    discount = kw.pop("discount", 0)
    return SimpleNamespace(
        created_at=NOW - timedelta(days=days_ago),
        items=lines,
        subtotal=subtotal,
        discount=discount,
        total=subtotal - discount,
        payment_status=kw.pop("payment_status", "paid"),
        order_status=kw.pop("order_status", "delivered"),
    )


ORDERS = [
    _order(0, [("KB-001", 2, 1_000_000)]),                       # tuần này, tháng này
    _order(2, [("HUB-001", 5, 200_000), ("KB-001", 1, 1_000_000)], discount=100_000),
    _order(1, [("MS-003", 9, 100_000)], payment_status="pending"),  # chưa thu tiền
    _order(3, [("MS-003", 9, 100_000)], order_status="refund_approved"),  # đã hoàn
    _order(10, [("HUB-001", 1, 200_000)]),                       # tuần trước
    _order(40, [("KB-001", 3, 1_000_000)]),                      # tháng 10
    _order(200, [("CAM-002", 1, 650_000)]),                      # đầu năm
]

PRODUCTS = [
    SimpleNamespace(sku="KB-001", name="Bàn phím", price=1_000_000, stock=18),
    SimpleNamespace(sku="HUB-001", name="Hub", price=200_000, stock=30),
    SimpleNamespace(sku="MS-003", name="Chuột", price=100_000, stock=2),
    SimpleNamespace(sku="CAM-002", name="Webcam", price=650_000, stock=0),
]


@pytest.mark.parametrize(
    ("question", "intent", "period", "offset", "limit"),
    [
        ("Doanh thu tuần này bao nhiêu?", "revenue", "week", 0, 5),
        ("doanh thu thang truoc", "revenue", "month", -1, 5),
        ("Doanh số quý này thế nào", "revenue", "quarter", 0, 5),
        ("Doanh thu năm nay", "revenue", "year", 0, 5),
        ("Doanh thu hôm nay", "revenue", "day", 0, 5),
        ("Doanh số sản phẩm nào bán chạy nhất tháng này?", "top_selling", "month", 0, 5),
        ("top 3 bán chạy tuần trước", "top_selling", "week", -1, 3),
        ("Sản phẩm nào tồn kho nhiều?", "overstock", "month", 0, 5),
        ("Top 5 sản phẩm tồn kho nhiều nhất", "overstock", "month", 0, 5),
        ("Top 3 sản phẩm sắp hết hàng", "low_stock", "month", 0, 3),
        ("Mã nào sắp hết hàng cần nhập thêm", "low_stock", "month", 0, 5),
        ("Tổng quan tuần này", "overview", "week", 0, 5),
        ("Chào bạn", "help", "month", 0, 5),
        # "so với quý trước" is the comparison, the asked period is still this quarter.
        ("Doanh thu quý này so với quý trước", "revenue", "quarter", 0, 5),
        ("Doanh thu tháng trước so với tháng này", "revenue", "month", -1, 5),
        ("doanh thu hôm qua", "revenue", "day", -1, 5),
        ("Doanh thu năm ngoái", "revenue", "year", -1, 5),
        ("Thống kê doanh số các sản phẩm tháng này", "top_selling", "month", 0, 5),
    ],
)
def test_parse_admin_question(question, intent, period, offset, limit):
    query = parse_admin_question(question)
    assert (query.intent, query.period, query.offset, query.limit) == (
        intent, period, offset, limit
    )


def test_period_range_uses_vietnam_calendar():
    start, end, label = period_range("week", NOW)
    assert (start.day, end.day, label) == (23, 30, "Tuần 23/11 – 29/11/2026")
    assert period_range("month", NOW, -1)[2] == "Tháng 10/2026"
    q_start, q_end, q_label = period_range("quarter", NOW)
    assert (q_start.month, q_end.year, q_end.month, q_label) == (10, 2027, 1, "Quý 4/2026")
    assert period_range("quarter", datetime(2026, 2, 1, tzinfo=VN_TZ), -1)[2] == "Quý 4/2025"
    assert period_range("year", NOW)[2] == "Năm 2026"
    assert period_range("month", datetime(2026, 1, 15, tzinfo=VN_TZ), -1)[2] == "Tháng 12/2025"


def test_revenue_counts_only_paid_non_refunded_orders_with_comparison():
    res = answer_question("Doanh thu tuần này", orders=ORDERS, products=PRODUCTS, now=NOW)
    metrics = {m["label"]: m for m in res.metrics}
    # 2.000.000 + (2.000.000 - 100.000); pending and refunded orders are excluded.
    assert metrics["Doanh thu"]["value"] == 3_900_000
    assert metrics["Đơn đã thanh toán"]["value"] == 2
    assert metrics["Giá trị TB/đơn"]["value"] == 1_950_000
    assert metrics["Đã chiết khấu"]["value"] == 100_000
    assert metrics["Kỳ trước · Tuần 16/11 – 22/11/2026"]["value"] == 200_000
    assert metrics["Doanh thu"]["change_pct"] == 1850.0
    assert "3.900.000₫" in res.answer and "tăng 1850,0% so với tuần trước" in res.answer
    assert [p["label"] for p in res.series][:2] == ["23/11", "24/11"] and len(res.series) == 7
    assert sum(p["value"] for p in res.series) == 3_900_000


def test_revenue_for_quarter_and_year_breaks_down_by_month():
    quarter = answer_question("doanh thu quý này", orders=ORDERS, products=PRODUCTS, now=NOW)
    assert [p["label"] for p in quarter.series] == ["T10", "T11", "T12"]
    assert quarter.metrics[0]["value"] == 3_900_000 + 200_000 + 3_000_000
    year = answer_question("doanh thu năm nay", orders=ORDERS, products=PRODUCTS, now=NOW)
    assert len(year.series) == 12
    assert year.metrics[0]["value"] == 3_900_000 + 200_000 + 3_000_000 + 650_000
    assert year.metrics[0]["change_pct"] is None
    assert "chưa có doanh thu năm trước" in year.answer


def test_top_selling_ranks_by_quantity():
    res = answer_question("top bán chạy tháng này", orders=ORDERS, products=PRODUCTS, now=NOW)
    assert res.table is not None
    assert [row[1] for row in res.table["rows"]] == ["HUB-001", "KB-001"]
    assert res.table["rows"][0][3] == 6 and res.table["rows"][1][3] == 3
    assert "HUB-001" in res.answer


def test_stock_answers():
    over = answer_question("tồn kho nhiều", orders=ORDERS, products=PRODUCTS, now=NOW)
    assert over.table is not None and over.table["rows"][0][0] == "HUB-001"
    low = answer_question("sắp hết hàng", orders=ORDERS, products=PRODUCTS, now=NOW)
    assert low.table is not None
    assert [row[0] for row in low.table["rows"]] == ["CAM-002", "MS-003"]
    assert "1 mã đã hết hàng" in low.answer


def test_empty_period_and_help():
    empty = answer_question("doanh thu hôm qua", orders=[], products=PRODUCTS, now=NOW)
    assert "chưa có đơn" in empty.answer
    help_res = answer_question("xin chào", orders=ORDERS, products=PRODUCTS, now=NOW)
    assert help_res.intent == "help" and help_res.suggestions


def test_explicit_period_and_comparison_follow_question():
    october = answer_question(
        "Doanh thu tháng 10/2026", orders=ORDERS, products=PRODUCTS, now=NOW
    )
    assert october.period_label == "Tháng 10/2026"
    assert october.metrics[0]["value"] == 3_000_000
    comparison = answer_question(
        "Doanh thu tháng trước so với tháng này", orders=ORDERS, products=PRODUCTS, now=NOW
    )
    assert comparison.metrics[-1]["label"].endswith("Tháng 11/2026")
    assert comparison.metrics[-1]["value"] == 4_100_000
    invalid = answer_question(
        "Doanh thu tháng 13/2026", orders=ORDERS, products=PRODUCTS, now=NOW
    )
    assert invalid.intent == "help" and invalid.metrics == []


def test_specific_stock_and_combined_sales_report():
    stock = answer_question(
        "Tồn kho MS-003 còn bao nhiêu?", orders=ORDERS, products=PRODUCTS, now=NOW
    )
    assert [row[0] for row in stock.table["rows"]] == ["MS-003"]
    combined = answer_question(
        "Doanh thu tháng này và top 1 sản phẩm bán chạy",
        orders=ORDERS,
        products=PRODUCTS,
        now=NOW,
    )
    assert combined.metrics[0]["value"] == 4_100_000
    assert combined.table["columns"][-1] == "Giá trị trước chiết khấu"
    assert len(combined.table["rows"]) == 1


async def test_admin_assistant_endpoint_requires_owner_and_answers(monkeypatch):
    import httpx
    from pydantic import SecretStr

    from app.api import admin
    from app.config import settings
    from app.db import get_session
    from app.main import app
    from app.models import Order, Product
    from app.services.owner_auth import issue_owner_token

    monkeypatch.setattr(settings, "owner_password", SecretStr("pw"))
    monkeypatch.setattr(admin, "datetime", SimpleNamespace(now=lambda _tz: NOW))
    captured = []

    class _Rows:
        def __init__(self, rows: list[Any]):
            self.rows = rows

        def scalars(self) -> "_Rows":
            return self

        def all(self) -> list[Any]:
            return self.rows

    class _Session:
        async def execute(self, stmt: Any) -> _Rows:
            captured.append(stmt)
            entity = stmt.column_descriptions[0]["entity"]
            return _Rows(ORDERS if entity is Order else PRODUCTS if entity is Product else [])

    async def _fake_session():
        yield _Session()

    app.dependency_overrides[get_session] = _fake_session
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            denied = await client.post("/api/admin/assistant", json={"question": "doanh thu"})
            assert captured == []
            help_response = await client.post(
                "/api/admin/assistant", json={"question": "Xin chào"},
                headers={"Authorization": f"Bearer {issue_owner_token()}"},
            )
            assert help_response.json()["intent"] == "help" and captured == []
            resp = await client.post(
                "/api/admin/assistant",
                json={"question": "Sản phẩm nào sắp hết hàng?"},
                headers={"Authorization": f"Bearer {issue_owner_token()}"},
            )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert denied.status_code == 401
    assert resp.status_code == 200
    body = resp.json()
    assert body["intent"] == "low_stock"
    assert body["table"]["columns"][0] == "SKU"
    assert body["suggestions"]
    assert [stmt.column_descriptions[0]["entity"] for stmt in captured] == [Order, Product]
    assert "orders.created_at" in str(captured[0].whereclause)
