import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from app.guardrails.checks import CODE_RE, SKU_RE
from app.services.customer_core import normalize_vn_phone

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
REPO_ROOT = DATA_DIR.parent.parent
FE_PUBLIC_DIR = REPO_ROOT / "fe" / "public"
TEST_IMAGES_DIR = DATA_DIR / "test_images"


def _load(name: str) -> list[dict]:
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def test_products_dataset_schema_stock_and_images() -> None:
    products = _load("products.json")
    assert len(products) == 50

    skus = [p["sku"] for p in products]
    assert len(set(skus)) == 50
    for sku in skus:
        assert SKU_RE.fullmatch(sku), f"Invalid SKU format: {sku}"

    out_of_stock = [p for p in products if p["stock"] == 0]
    low_stock = [p for p in products if 1 <= p["stock"] <= 4]
    assert any(p["sku"] == "CHG-002" for p in out_of_stock)
    assert len(out_of_stock) >= 4
    assert len(low_stock) >= 4

    sha_hashes: set[str] = set()
    for p in products:
        assert isinstance(p["price"], int) and p["price"] > 0
        assert isinstance(p["specs"], dict) and p["specs"]
        img_url = p.get("image_url")
        expected_url = f"/products/{p['sku']}.webp"
        assert img_url == expected_url, f"Expected {expected_url}, got {img_url}"
        img_path = FE_PUBLIC_DIR / img_url.lstrip("/")
        assert img_path.is_file() and img_path.stat().st_size > 2000, (
            f"Missing or empty image: {img_path}"
        )
        sha_hashes.add(hashlib.sha256(img_path.read_bytes()).hexdigest())
    assert len(sha_hashes) == 50, "Product images must be unique across all 50 SKUs"


def test_faqs_and_edges_graphrag_integrity() -> None:
    products = _load("products.json")
    faqs = _load("faqs.json")
    edges = _load("edges.json")
    prod_map = {p["sku"]: p for p in products}

    assert len(faqs) == 20
    assert len(edges) >= 100

    src_skus: set[str] = set()
    for edge in edges:
        if edge["src_type"] == "product":
            assert edge["src_id"] in prod_map
            src_skus.add(edge["src_id"])
        if edge["dst_type"] == "product":
            assert edge["dst_id"] in prod_map
        elif edge["dst_type"] == "faq":
            idx = int(edge["dst_faq_index"])
            assert 0 <= idx < len(faqs)

    assert src_skus == set(prod_map.keys())
    for sku, prod in prod_map.items():
        if prod["stock"] == 0:
            replaces = [
                e["dst_id"]
                for e in edges
                if e["src_id"] == sku and e["rel"] == "REPLACES" and e["dst_type"] == "product"
            ]
            assert replaces, f"Out-of-stock SKU {sku} missing REPLACES edge"
            assert any(prod_map[dst]["stock"] > 0 for dst in replaces)


def test_customers_orders_receipts_and_tickets_consistency() -> None:
    products = {p["sku"]: p for p in _load("products.json")}
    customers = _load("customers.json")
    orders = _load("orders.json")
    receipts = _load("payment_receipts.json")
    tickets = _load("tickets.json")

    assert len(customers) == 8
    phones = set()
    for c in customers:
        norm = normalize_vn_phone(c["phone"])
        assert norm == c["phone"], f"Non-normalized phone: {c['phone']}"
        assert c["email"].endswith(("@example.com", ".example.com"))
        assert c["customer_type"] in {"retail", "b2b"}
        phones.add(norm)
    assert len(phones) == len(customers)

    assert len(orders) == 49
    # Order codes follow the insert order so new orders continue the DH-xxxx sequence.
    assert [o["order_code"] for o in orders] == [f"DH-{i:04d}" for i in range(1, 50)]
    order_codes = set()
    for o in orders:
        assert CODE_RE.fullmatch(o["order_code"])
        assert o["customer_phone"] in phones
        order_codes.add(o["order_code"])
        subtotal = 0
        total_qty = 0
        for item in o["items"]:
            p = products[item["sku"]]
            assert item["unit_price"] == p["price"]
            assert item["line_total"] == p["price"] * item["qty"]
            subtotal += item["line_total"]
            total_qty += item["qty"]
        assert o["subtotal"] == subtotal
        expected_discount = 0
        if total_qty >= 10:
            pct = min(products[it["sku"]]["wholesale_discount_pct"] for it in o["items"])
            expected_discount = int(
                (Decimal(subtotal) * Decimal(pct) / Decimal("100")).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                )
            )
        assert o["discount"] == expected_discount
        assert o["total"] == subtotal - expected_discount

    assert len(receipts) == 3
    tx_refs = [r["tx_ref"] for r in receipts]
    assert len(set(tx_refs)) == 3
    for r in receipts:
        assert r["order_code"] in order_codes

    assert len(tickets) == 2
    for t in tickets:
        assert CODE_RE.fullmatch(t["code"])
        assert t["order_code"] in order_codes

    # The seeded discount request must sit on an order that can still be repriced.
    by_code = {o["order_code"]: o for o in orders}
    for t in tickets:
        if t["kind"] == "approval" and t["payload"].get("approval_kind") == "b2b_discount":
            assert by_code[t["order_code"]]["payment_status"] == "pending"
            assert by_code[t["order_code"]]["order_status"] == "created"

    # 12 months of history so the owner's weekly/monthly/quarterly/yearly stats are meaningful.
    ages = [o["days_ago"] for o in orders]
    assert min(ages) == 0 and max(ages) >= 300
    assert sum(1 for a in ages if a <= 30) >= 10


def test_vision_test_images_exist() -> None:
    expected = [
        "bill_valid_DH0005.png",
        "bill_wrong_amount_DH0005.png",
        "bill_duplicate_txref.png",
        "b2b_shopping_list.png",
        "desk_setup_sample.png",
        "desk_messy_cables.png",
    ]
    for name in expected:
        path = TEST_IMAGES_DIR / name
        assert path.is_file() and path.stat().st_size > 5000, f"Missing test image: {path}"
