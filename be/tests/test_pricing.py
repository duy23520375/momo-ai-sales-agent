from app.services.pricing_core import ProductLike, compute_quote


def _sample_catalog() -> dict[str, ProductLike]:
    return {
        "KB-001": ProductLike(
            sku="KB-001", name="Bàn phím KeyFlow K2 Pro", price=1_890_000, stock=10
        ),
        "HUB-001": ProductLike(sku="HUB-001", name="Hub USB-C 7-in-1", price=890_000, stock=20),
        "CHG-001": ProductLike(sku="CHG-001", name="Sạc GaN 65W", price=690_000, stock=5),
        "CHG-002": ProductLike(sku="CHG-002", name="Sạc GaN 100W", price=1_190_000, stock=0),
    }


def test_subtotal_single_item():
    quote = compute_quote(_sample_catalog(), [{"sku": "HUB-001", "qty": 1}])
    assert quote["subtotal"] == 890_000
    assert quote["discount"] == 0
    assert quote["total"] == 890_000
    assert quote["installment"] is None
    assert quote["warnings"] == []


def test_out_of_stock_and_insufficient_stock_warnings():
    quote = compute_quote(
        _sample_catalog(),
        [
            {"sku": "CHG-002", "qty": 1},
            {"sku": "CHG-001", "qty": 99},
            {"sku": "HUB-001", "qty": 1},
        ],
    )
    assert quote["total"] == 890_000
    assert len(quote["lines"]) == 1
    assert "OUT_OF_STOCK:CHG-002" in quote["warnings"]
    assert "INSUFFICIENT_STOCK:CHG-001:available=5" in quote["warnings"]


def test_wholesale_discount_applied_at_threshold():
    quote = compute_quote(_sample_catalog(), [{"sku": "HUB-001", "qty": 10}])
    assert quote["subtotal"] == 8_900_000
    assert quote["discount"] == 445_000
    assert quote["total"] == 8_455_000


def test_owner_discount_replaces_automatic_discount():
    quote = compute_quote(
        _sample_catalog(), [{"sku": "HUB-001", "qty": 10}], approved_discount_pct=15,
    )
    assert quote["discount"] == 1_335_000
    assert quote["total"] == 7_565_000


def test_installment_transfers_rounding_difference_to_last_month():
    # 2 * 890_000 + 690_000 = 2_470_000 -> / 6 = 411_666.666... -> 411_667
    quote = compute_quote(
        _sample_catalog(),
        [{"sku": "HUB-001", "qty": 2}, {"sku": "CHG-001", "qty": 1}],
        installment_months=6,
    )
    assert quote["total"] == 2_470_000
    assert quote["installment"] == {"months": 6, "monthly": 411_667, "final_monthly": 411_665}
    assert quote["warnings"] == []


def test_three_month_installment_totals_exact_order_amount():
    quote = compute_quote(_sample_catalog(), [{"sku": "HUB-001", "qty": 2}], installment_months=3)
    assert quote["total"] == 1_780_000
    assert quote["installment"] == {"months": 3, "monthly": 593_334, "final_monthly": 593_332}


def test_installment_not_eligible_below_min_total_or_bad_months():
    low_total = compute_quote(
        _sample_catalog(),
        [{"sku": "HUB-001", "qty": 1}],
        installment_months=3,
    )
    assert low_total["installment"] is None
    assert "INSTALLMENT_NOT_ELIGIBLE:min_total=1500000" in low_total["warnings"]

    bad_months = compute_quote(
        _sample_catalog(),
        [{"sku": "KB-001", "qty": 1}],
        installment_months=12,
    )
    assert bad_months["installment"] is None
    assert "INSTALLMENT_NOT_ELIGIBLE:months=12" in bad_months["warnings"]


def test_lowercase_sku_duplicate_aggregation_and_bool_qty_rejected():
    quote = compute_quote(
        _sample_catalog(),
        [
            {"sku": "kb-001", "qty": 1},
            {"sku": "chg-001", "qty": 3},
            {"sku": "CHG-001", "qty": 3},  # total 6 > CHG-001 stock 5 -> must warn
            {"sku": "HUB-001", "qty": True},
        ],
    )
    assert [line["sku"] for line in quote["lines"]] == ["KB-001"]
    assert quote["total"] == 1_890_000
    assert "INSUFFICIENT_STOCK:CHG-001:available=5" in quote["warnings"]
    assert "INVALID_ITEM:HUB-001" in quote["warnings"]
