import asyncio
from dataclasses import dataclass
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from sqlalchemy.dialects import postgresql

from app.agent.graph import build_graph
from app.agent.tools import orders as orders_tool_module
from app.agent.tools.orders import create_order_with_qr
from app.api import chat as chat_api_module
from app.api.chat import (
    _artifact_dedup_key,
    _extract_tool_artifacts,
    _summarize_tool_output,
    stream_chat,
)
from app.guardrails.checks import ToolRecord, run_guardrails
from app.models import Order, Ticket
from app.schemas import ChatRequest
from app.services import order_core
from app.services.customer_core import DEFAULT_CUSTOMER_NAME, normalize_vn_phone
from app.services.order_core import (
    aggregate_order_items,
    create_order_in_session,
    format_order_code,
    is_explicit_user_confirmation,
)


@dataclass
class FakeProduct:
    sku: str
    name: str
    category: str
    price: int
    stock: int
    wholesale_min_qty: int = 10
    wholesale_discount_pct: int = 5


@dataclass
class FakeCustomer:
    id: int
    name: str
    phone: str
    customer_type: str = "retail"


@dataclass
class FakeEdge:
    src_type: str
    src_id: str
    rel: str
    dst_type: str
    dst_id: str


class _FakeScalars:
    def __init__(self, values: list[Any]) -> None:
        self._values = values

    def all(self) -> list[Any]:
        return list(self._values)

    def first(self) -> Any:
        return self._values[0] if self._values else None


class _FakeResult:
    def __init__(self, values: list[Any]) -> None:
        self._values = values

    def scalars(self) -> _FakeScalars:
        return _FakeScalars(self._values)

    def one(self) -> Any:
        assert len(self._values) == 1
        return self._values[0]

    def first(self) -> Any:
        return self._values[0] if self._values else None


class _FakeTransaction:
    def __init__(self, session: "FakeAsyncSession") -> None:
        self._session = session
        self._stock_snapshot: dict[str, int] = {}
        self._orders_len = 0
        self._customers_snapshot: list[FakeCustomer] = []

    async def __aenter__(self) -> "_FakeTransaction":
        self._stock_snapshot = {sku: p.stock for sku, p in self._session.products.items()}
        self._orders_len = len(self._session.orders)
        self._customers_snapshot = [
            FakeCustomer(id=c.id, name=c.name, phone=c.phone, customer_type=c.customer_type)
            for c in self._session.customers
        ]
        self._session.in_tx = True
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self._session.in_tx = False
        if exc_type is not None:
            for sku, stock in self._stock_snapshot.items():
                self._session.products[sku].stock = stock
            del self._session.orders[self._orders_len :]
            self._session.customers[:] = self._customers_snapshot
            self._session.rolled_back = True
        else:
            self._session.committed = True
        return False


class FakeAsyncSession:
    """In-memory async SQLAlchemy session double supporting PG upsert & sequence IDs."""

    def __init__(
        self,
        products: list[FakeProduct],
        customers: list[FakeCustomer] | None = None,
        edges: list[FakeEdge] | None = None,
        next_order_id: int = 2,
    ) -> None:
        self.products = {p.sku: p for p in products}
        self.customers: list[FakeCustomer] = list(customers or [])
        self._next_customer_id = max((c.id for c in self.customers), default=0) + 1
        self._next_order_id = next_order_id
        self.edges = edges or []
        self.orders: list[Order] = []
        self.executed_stmts: list[Any] = []
        self.in_tx = False
        self.committed = False
        self.rolled_back = False

    def begin(self) -> _FakeTransaction:
        return _FakeTransaction(self)

    def add(self, obj: Any) -> None:
        if isinstance(obj, Order):
            self.orders.append(obj)

    async def flush(self) -> None:
        for order in self.orders:
            if order.id is None:
                order.id = self._next_order_id
                self._next_order_id += 1

    async def __aenter__(self) -> "FakeAsyncSession":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False

    async def execute(self, stmt: Any) -> _FakeResult:
        self.executed_stmts.append(stmt)
        compiled = stmt.compile(dialect=postgresql.dialect())
        params = compiled.params
        sql = str(compiled)

        if sql.startswith("INSERT INTO customers"):
            phone = str(params["phone"])
            name = str(params["name"])
            customer_type = str(params.get("customer_type", "retail"))
            existing = next((c for c in self.customers if c.phone == phone), None)
            if existing is not None:
                if existing.name == DEFAULT_CUSTOMER_NAME:
                    existing.name = name
                if customer_type == "b2b":
                    existing.customer_type = "b2b"
                return _FakeResult([(existing.id, existing.name)])
            created = FakeCustomer(
                id=self._next_customer_id,
                name=name,
                phone=phone,
                customer_type=customer_type,
            )
            self._next_customer_id += 1
            self.customers.append(created)
            return _FakeResult([(created.id, created.name)])

        if "FROM products" in sql:
            rows = list(self.products.values())
            for key, val in params.items():
                if key.startswith("sku_") and isinstance(val, (list, tuple, set)):
                    if "NOT IN" in sql:
                        rows = [p for p in rows if p.sku not in val]
                    else:
                        rows = [p for p in rows if p.sku in val]
                elif key.startswith("category_") and isinstance(val, (list, tuple, set)):
                    rows = [p for p in rows if p.category in val]
            if "products.stock >" in sql:
                rows = [p for p in rows if p.stock > 0]
            rows.sort(key=lambda p: p.sku)
            return _FakeResult(rows)

        if "FROM kb_edges" in sql:
            src_ids: set[str] = set()
            allowed_rels: set[str] | None = None
            for key, val in params.items():
                if key.startswith("src_id_") and isinstance(val, (list, tuple, set)):
                    src_ids.update(val)
                elif key.startswith("rel_") and isinstance(val, (list, tuple, set)):
                    allowed_rels = set(val)
            matched_edges = [
                e
                for e in self.edges
                if e.src_type == "product"
                and e.dst_type == "product"
                and e.src_id in src_ids
                and (allowed_rels is None or e.rel in allowed_rels)
            ]
            return _FakeResult(matched_edges)

        return _FakeResult([])


def _build_fake_session() -> FakeAsyncSession:
    return FakeAsyncSession(
        products=[
            FakeProduct(
                sku="KB-001",
                name="Bàn phím KeyFlow K2 Pro",
                category="Bàn phím",
                price=1_890_000,
                stock=10,
            ),
            FakeProduct(
                sku="KB-002",
                name="Bàn phím KeyFlow Mini 65",
                category="Bàn phím",
                price=890_000,
                stock=15,
            ),
            FakeProduct(
                sku="KB-009",
                name="Bàn phím hết hàng demo",
                category="Bàn phím",
                price=1_500_000,
                stock=0,
            ),
            FakeProduct(
                sku="MS-001",
                name="Chuột công thái học ErgoGlide Master 3S",
                category="Chuột",
                price=1_490_000,
                stock=20,
            ),
            FakeProduct(
                sku="HUB-001",
                name="Hub USB-C 7-in-1 Pro",
                category="Hub",
                price=890_000,
                stock=20,
            ),
            FakeProduct(
                sku="CHG-001",
                name="Sạc GaN 65W",
                category="Sạc",
                price=690_000,
                stock=5,
            ),
            FakeProduct(
                sku="CHG-002",
                name="Sạc GaN 100W",
                category="Sạc",
                price=1_190_000,
                stock=0,
            ),
            FakeProduct(
                sku="WR-001",
                name="Kê tay gỗ óc chó 75%",
                category="Phụ kiện",
                price=350_000,
                stock=12,
            ),
        ],
        customers=[
            FakeCustomer(id=7, name="Nguyễn Văn An", phone="0901000111"),
            FakeCustomer(id=9, name=DEFAULT_CUSTOMER_NAME, phone="0903333444"),
        ],
        edges=[
            FakeEdge("product", "KB-001", "ACCESSORY_OF", "product", "WR-001"),
            FakeEdge("product", "KB-009", "ACCESSORY_OF", "product", "WR-001"),
            FakeEdge("product", "KB-009", "RELATED", "product", "MS-001"),
            FakeEdge("product", "KB-009", "REPLACES", "product", "KB-002"),
            FakeEdge("product", "CHG-002", "RELATED", "product", "CHG-001"),
        ],
        next_order_id=2,
    )


def test_pure_helpers():
    assert normalize_vn_phone(" +84 901.000-111 ") == "0901000111"
    assert normalize_vn_phone("abc123") is None
    assert aggregate_order_items(
        [{"sku": "kb-001", "qty": 1}, {"sku": "HUB-001", "qty": 2}, {"sku": "KB-001", "qty": 2}]
    ) == [{"sku": "KB-001", "qty": 3}, {"sku": "HUB-001", "qty": 2}]
    with pytest.raises(ValueError):
        aggregate_order_items([{"sku": "KB-001", "qty": 1.9}])
    with pytest.raises(ValueError):
        aggregate_order_items([{"sku": "KB-001", "qty": True}])
    assert format_order_code(1) == "DH-0001"
    assert format_order_code(42) == "DH-0042"
    assert format_order_code(12345) == "DH-12345"


async def test_rejects_when_not_confirmed_without_touching_db(monkeypatch: pytest.MonkeyPatch):
    db_called = False

    def _fail_session_local():
        nonlocal db_called
        db_called = True
        raise AssertionError("DB should not be opened before confirmation")

    monkeypatch.setattr(orders_tool_module, "SessionLocal", _fail_session_local)

    result = await create_order_with_qr.ainvoke(
        {
            "name": "Nguyễn Văn An",
            "phone": "0901000111",
            "address": "123 Nguyễn Văn Linh, Q7, TP.HCM",
            "items": [{"sku": "KB-001", "qty": 1}],
            "payment_method": "vietqr",
            "confirmed_by_user": False,
        }
    )

    assert result["ok"] is False
    assert result["error"] == "CONFIRMATION_REQUIRED"
    assert db_called is False


async def test_validation_errors_reject_cleanly():
    session = _build_fake_session()

    bad_phone = await create_order_in_session(
        session,
        name="Nguyễn Văn An",
        phone="not-a-phone",
        address="123 Q7",
        items=[{"sku": "KB-001", "qty": 1}],
        payment_method="vietqr",
        installment_months=None,
        confirmed_by_user=True,
    )
    assert bad_phone["ok"] is False
    assert bad_phone["error"] == "INVALID_PHONE"

    bad_method = await create_order_in_session(
        session,
        name="Nguyễn Văn An",
        phone="0901000111",
        address="123 Q7",
        items=[{"sku": "KB-001", "qty": 1}],
        payment_method="crypto",
        installment_months=None,
        confirmed_by_user=True,
    )
    assert bad_method["ok"] is False
    assert bad_method["error"] == "INVALID_PAYMENT_METHOD"

    unknown_sku = await create_order_in_session(
        session,
        name="Nguyễn Văn An",
        phone="0901000111",
        address="123 Q7",
        items=[{"sku": "NOPE-999", "qty": 1}],
        payment_method="vietqr",
        installment_months=None,
        confirmed_by_user=True,
    )
    assert unknown_sku["ok"] is False
    assert unknown_sku["error"] == "UNKNOWN_SKU"
    assert session.rolled_back is True


async def test_create_order_success_locks_rows_deducts_stock_and_returns_qr_artifact(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "shop_bank_id", "970422")
    monkeypatch.setattr(settings, "shop_account_no", "123456789")
    monkeypatch.setattr(settings, "shop_account_name", "TECHDESK")
    session = _build_fake_session()

    result = await create_order_in_session(
        session,
        name="Nguyễn Văn An",
        phone="0901 000 111",
        address="123 Nguyễn Văn Linh, Quận 7, TP.HCM",
        items=[{"sku": "KB-001", "qty": 1}, {"sku": "KB-001", "qty": 1}],
        payment_method="vietqr",
        installment_months=None,
        confirmed_by_user=True,
    )

    assert result["ok"] is True
    assert session.committed is True
    assert session.rolled_back is False
    assert result["order_code"] == "DH-0002"
    assert result["customer_name"] == "Nguyễn Văn An"
    assert result["subtotal"] == 3_780_000
    assert result["discount"] == 0
    assert result["total"] == 3_780_000
    assert result["amount"] == 3_780_000
    assert result["remaining_stock"] == {"KB-001": 8}
    assert session.products["KB-001"].stock == 8
    assert len(session.orders) == 1
    saved_order = session.orders[0]
    assert saved_order.id == 2
    assert saved_order.order_code == "DH-0002"
    assert saved_order.customer_id == 7
    assert saved_order.total == 3_780_000
    assert saved_order.payment_status == "pending"
    assert saved_order.order_status == "created"

    pg_dialect = postgresql.dialect()
    compiled_sqls = [str(s.compile(dialect=pg_dialect)) for s in session.executed_stmts]
    product_selects = [
        s for s, sql in zip(session.executed_stmts, compiled_sqls, strict=True)
        if "FROM products" in sql
    ]
    assert any(getattr(s, "_for_update_arg", None) is not None for s in product_selects)
    upsert_sqls = [sql for sql in compiled_sqls if "ON CONFLICT (phone) DO UPDATE" in sql]
    assert len(upsert_sqls) == 1
    assert "CASE WHEN (customers.name =" in upsert_sqls[0]

    artifact = result["artifact"]
    assert artifact["type"] == "qr"
    assert artifact["order_code"] == "DH-0002"
    assert artifact["amount"] == 3_780_000
    assert "amount=3780000" in artifact["url"]
    assert "addInfo=DH-0002" in artifact["url"]
    assert [r["sku"] for r in result["related"]] == ["WR-001"]
    violations = run_guardrails(
        "Dạ em đã tạo đơn DH-0002 với tổng tiền 3.780.000đ cho anh ạ.",
        [ToolRecord(name="create_order_with_qr", ok=True, output=result)],
    )
    assert violations == []
    summary = _summarize_tool_output("create_order_with_qr", True, result)
    assert summary == "Đơn DH-0002 · 3.780.000₫"


async def test_unconfigured_vietqr_creates_order_without_transfer_details(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "shop_account_no", "0000000000")
    session = _build_fake_session()
    result = await create_order_in_session(
        session,
        name="Nguyễn Văn An",
        phone="0901000111",
        address="123 Nguyễn Văn Linh, TP.HCM",
        items=[{"sku": "KB-001", "qty": 1}],
        payment_method="vietqr",
        installment_months=None,
        confirmed_by_user=True,
    )

    assert result["ok"] and session.committed
    assert result["payment_status"] == "pending"
    assert result["vietqr_url"] is None
    assert result["artifact"]["url"] == ""
    assert "account_no" not in result["artifact"]


async def test_create_order_b2b_saves_b2b_customer_and_updates_default_customer_name():
    session = _build_fake_session()

    result = await create_order_in_session(
        session,
        name="Công ty ABC",
        phone="0909888777",
        address="45 Lê Lợi, Q1, TP.HCM",
        items=[{"sku": "HUB-001", "qty": 10}],
        payment_method="installment",
        installment_months=6,
        confirmed_by_user=True,
    )

    assert result["ok"] is True
    assert result["subtotal"] == 8_900_000
    assert result["discount"] == 445_000
    assert result["total"] == 8_455_000
    assert result["installment"] == {
        "months": 6,
        "monthly": 1_409_167,
        "final_monthly": 1_409_165,
    }
    assert session.products["HUB-001"].stock == 10
    new_b2b = next(c for c in session.customers if c.phone == "0909888777")
    assert new_b2b.name == "Công ty ABC"
    assert new_b2b.customer_type == "b2b"
    assert session.orders[0].customer_id == new_b2b.id
    assert session.orders[0].installment_months == 6

    pg_dialect = postgresql.dialect()
    upsert_sqls = [
        str(s.compile(dialect=pg_dialect))
        for s in session.executed_stmts
        if "ON CONFLICT (phone) DO UPDATE" in str(s.compile(dialect=pg_dialect))
    ]
    assert any("customer_type =" in sql for sql in upsert_sqls)

    result2 = await create_order_in_session(
        session,
        name="Trần Việt Tiến",
        phone="0903333444",
        address="88 Võ Văn Kiệt, Q1, TP.HCM",
        items=[{"sku": "CHG-001", "qty": 1}],
        payment_method="vietqr",
        installment_months=None,
        confirmed_by_user=True,
    )
    assert result2["ok"] is True
    assert result2["order_code"] == "DH-0003"
    assert result2["customer_name"] == "Trần Việt Tiến"
    updated_cust = next(c for c in session.customers if c.phone == "0903333444")
    assert updated_cust.name == "Trần Việt Tiến"


async def test_vietqr_ignores_installment_months_and_installment_below_min_rolls_back():
    session = _build_fake_session()

    ok_res = await create_order_in_session(
        session,
        name="Nguyễn Văn An",
        phone="0901000111",
        address="123 Q7",
        items=[{"sku": "CHG-001", "qty": 1}],
        payment_method="vietqr",
        installment_months=3,
        confirmed_by_user=True,
    )
    assert ok_res["ok"] is True
    assert ok_res["installment"] is None
    assert session.orders[0].installment_months is None

    session2 = _build_fake_session()
    fail_res = await create_order_in_session(
        session2,
        name="Nguyễn Văn An",
        phone="0901000111",
        address="123 Q7",
        items=[{"sku": "CHG-001", "qty": 1}],
        payment_method="installment",
        installment_months=3,
        confirmed_by_user=True,
    )
    assert fail_res["ok"] is False
    assert fail_res["error"] == "INSTALLMENT_NOT_ELIGIBLE"
    assert session2.rolled_back is True
    assert session2.products["CHG-001"].stock == 5


@pytest.mark.parametrize(
    ("ticket_code", "ticket_status", "confirmed_code", "confirmed_total", "expected_total"),
    [
        ("AP-0015", "approved", "AP-0015", 756_500, 756_500),
        ("AP-0015", "approved", None, 890_000, None),
        ("AP-0015", "approved", "AP-0015", 756_499, None),
        ("AP-0016", "approved", "AP-0015", 756_500, None),
        (None, None, "AP-0015", 756_500, None),
        (None, None, None, 890_000, 890_000),
        ("AP-0015", "pending", None, 890_000, 890_000),
        ("AP-0015", "open", None, 890_000, 890_000),
        ("AP-0015", "pending", "AP-0015", 756_500, None),
    ],
)
async def test_checkout_honors_only_the_confirmed_draft_discount(
    monkeypatch: pytest.MonkeyPatch,
    ticket_code: str | None,
    ticket_status: str | None,
    confirmed_code: str | None,
    confirmed_total: int,
    expected_total: int | None,
) -> None:
    from app.config import settings

    monkeypatch.setattr(settings, "shop_bank_id", "970422")
    monkeypatch.setattr(settings, "shop_account_no", "123456789")
    monkeypatch.setattr(settings, "shop_account_name", "TECHDESK")
    session = _build_fake_session()
    ticket = (
        Ticket(code=ticket_code, status=ticket_status, payload={"approved_discount_pct": 15})
        if ticket_code else None
    )

    async def find_draft_discount(db, chat_session_id, items, *, lock=False):
        assert db is session and session.in_tx and lock
        assert chat_session_id == "checkout-chat"
        assert items == [{"sku": "HUB-001", "qty": 1}]
        return ticket

    monkeypatch.setattr(order_core, "find_draft_discount", find_draft_discount, raising=False)
    monkeypatch.setattr(orders_tool_module, "SessionLocal", lambda: session)
    result = await create_order_with_qr.ainvoke(
        {
            "name": "Nguyễn Văn An",
            "phone": "0901000111",
            "address": "123 Q7",
            "items": [{"sku": "HUB-001", "qty": 1}],
            "confirmed_by_user": True,
        },
        config={"configurable": {
            "chat_session_id": "checkout-chat",
            "confirmed_quote_total": confirmed_total,
            "confirmed_quote_approval_code": confirmed_code,
        }},
    )

    if expected_total is None:
        assert result["ok"] is False
        assert result["error"] == "QUOTE_CHANGED"
        assert not session.orders
        assert session.products["HUB-001"].stock == 20
        assert ticket is None or ticket.order_code is None
    else:
        assert result["ok"] is True
        assert result["total"] == result["artifact"]["amount"] == expected_total
        assert f"amount={expected_total}" in result["artifact"]["url"]
        assert session.orders[0].total == expected_total
        assert session.products["HUB-001"].stock == 19
        assert result.get("approval_code") == confirmed_code
        if ticket is not None:
            assert ticket.order_code == result["order_code"]
            assert ticket.status == ticket_status


async def test_out_of_stock_rollback_excludes_accessories_and_cross_category_related():
    session = _build_fake_session()

    # KB-009 (Bàn phím) has ACCESSORY_OF->WR-001, RELATED->MS-001 (Chuột, cross-category),
    # and REPLACES->KB-002 (Bàn phím). Only KB-002 should be suggested as replacement!
    result = await create_order_in_session(
        session,
        name="Nguyễn Văn An",
        phone="0901000111",
        address="123 Nguyễn Văn Linh, Q7, TP.HCM",
        items=[{"sku": "KB-001", "qty": 1}, {"sku": "KB-009", "qty": 1}],
        payment_method="vietqr",
        installment_months=None,
        confirmed_by_user=True,
    )

    assert result["ok"] is False
    assert result["error"] == "OUT_OF_STOCK"
    assert session.rolled_back is True
    assert session.committed is False
    assert session.products["KB-001"].stock == 10
    assert session.orders == []
    related_skus = [r["sku"] for r in result.get("related", [])]
    assert "KB-002" in related_skus
    assert "WR-001" not in related_skus
    assert "MS-001" not in related_skus
    violations = run_guardrails(
        "Dạ mẫu KB-009 đã hết hàng, anh/chị tham khảo mẫu KB-002 giá 890.000đ đang còn hàng ạ.",
        [
            ToolRecord(name="create_order_with_qr", ok=False, output=result),
            ToolRecord(
                name="search_products",
                ok=True,
                output={"items": [{"sku": "KB-009"}]},
            ),
        ],
    )
    assert violations == []


async def test_insufficient_stock_rolls_back_without_partial_deduction():
    session = _build_fake_session()

    result = await create_order_in_session(
        session,
        name="Nguyễn Văn An",
        phone="0901000111",
        address="123 Nguyễn Văn Linh, Q7, TP.HCM",
        items=[{"sku": "KB-001", "qty": 2}, {"sku": "CHG-001", "qty": 99}],
        payment_method="vietqr",
        installment_months=None,
        confirmed_by_user=True,
    )

    assert result["ok"] is False
    assert result["error"] == "INSUFFICIENT_STOCK"
    assert session.rolled_back is True
    assert session.products["KB-001"].stock == 10
    assert session.products["CHG-001"].stock == 5
    assert session.orders == []


async def test_cod_payment_creates_order_without_qr_artifact():
    session = _build_fake_session()

    result = await create_order_in_session(
        session,
        name="Trần Minh",
        phone="0902000222",
        address="12 Pasteur, Q3, TP.HCM",
        items=[{"sku": "CHG-001", "qty": 1}],
        payment_method="cod",
        installment_months=None,
        confirmed_by_user=True,
    )

    assert result["ok"] is True
    assert result["payment_method"] == "cod"
    assert result["vietqr_url"] is None
    assert "artifact" not in result
    assert session.products["CHG-001"].stock == 4


async def test_graph_blocks_quote_and_order_chaining_even_on_turn_2_after_greeting():
    """Turn 1 greeting + Turn 2 chaining calculate_quote -> create_order_with_qr(True)
    in the SAME turn must still be blocked at tools_node!
    """
    order_tool_invoked = False

    @tool
    async def stub_calculate_quote() -> dict[str, Any]:
        """Stub quote tool."""
        return {
            "ok": True,
            "lines": [
                {"sku": "KB-001", "qty": 1, "unit_price": 1_890_000, "line_total": 1_890_000}
            ],
            "total": 1_890_000,
        }

    stub_calculate_quote.name = "calculate_quote"

    @tool
    async def stub_create_order_with_qr(
        items: list[dict[str, Any]],
        confirmed_by_user: bool = False,
    ) -> dict[str, Any]:
        """Stub create_order_with_qr tool."""
        nonlocal order_tool_invoked
        order_tool_invoked = True
        return {"ok": True, "order_code": "DH-0002", "total": 1_890_000}

    stub_create_order_with_qr.name = "create_order_with_qr"

    class _Turn2BypassLLM:
        def __init__(self) -> None:
            self.step = 0

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.step += 1
            if self.step == 1:
                return AIMessage(content="Dạ TechDesk xin chào anh/chị ạ!")
            if self.step == 2:
                return AIMessage(
                    content="",
                    tool_calls=[{"name": "calculate_quote", "args": {}, "id": "q-1"}],
                )
            if self.step == 3:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "confirmed_by_user": True,
                            },
                            "id": "o-1",
                        }
                    ],
                )
            return AIMessage(
                content="Dạ tổng đơn 1.890.000đ, anh/chị xác nhận giúp em để em chốt đơn nhé."
            )

    graph = build_graph(
        llm=_Turn2BypassLLM(),
        tools_by_name={
            "calculate_quote": stub_calculate_quote,
            "create_order_with_qr": stub_create_order_with_qr,
        },
    )
    cfg = {"configurable": {"thread_id": "thread-turn2-bypass"}, "recursion_limit": 25}

    # Turn 1: Greeting only
    await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Chào shop")],
            "turn_id": "t-greet",
            "guard_retries": 0,
        },
        config=cfg,
    )

    # Turn 2: User asks to buy -> LLM chains calculate_quote + create_order_with_qr(True)
    result = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Đặt giúp mình 1 KB-001 giao 123 Q7, An 0901000111")],
            "turn_id": "t-bypass",
            "guard_retries": 0,
        },
        config=cfg,
    )

    assert order_tool_invoked is False
    order_recs = [r for r in result["tool_records"] if r["name"] == "create_order_with_qr"]
    assert len(order_recs) == 1
    assert order_recs[0]["ok"] is False
    assert order_recs[0]["output"]["error"] == "CONFIRMATION_REQUIRED"
    assert result["guard_result"]["passed"] is True


@pytest.mark.parametrize("has_account", [False, True])
async def test_graph_allows_confirmed_quote_once_and_blocks_cross_turn_duplicate(has_account):
    call_count = 0
    qr_url = "https://img.vietqr.io/image/970422-1234-compact2.png" if has_account else ""

    @tool
    async def stub_calculate_quote() -> dict[str, Any]:
        """Stub quote tool."""
        return {
            "ok": True,
            "lines": [
                {"sku": "KB-001", "qty": 1, "unit_price": 1_890_000, "line_total": 1_890_000}
            ],
            "total": 1_890_000,
        }

    stub_calculate_quote.name = "calculate_quote"

    @tool
    async def stub_create_order_with_qr(
        items: list[dict[str, Any]],
        confirmed_by_user: bool = False,
    ) -> dict[str, Any]:
        """Stub create_order_with_qr counting invocations."""
        nonlocal call_count
        call_count += 1
        return {
            "ok": True,
            "order_code": f"DH-000{call_count + 1}",
            "total": 1_890_000,
            "payment_method": "vietqr",
            "payment_status": "pending",
            "vietqr_url": qr_url or None,
            "artifact": {
                "type": "qr",
                "order_code": f"DH-000{call_count + 1}",
                "amount": 1_890_000,
                "url": qr_url,
            },
        }

    stub_create_order_with_qr.name = "create_order_with_qr"

    class _ThreeTurnLLM:
        def __init__(self) -> None:
            self.step = 0

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.step += 1
            if self.step == 1:
                return AIMessage(
                    content="",
                    tool_calls=[{"name": "calculate_quote", "args": {}, "id": "q-1"}],
                )
            if self.step == 2:
                return AIMessage(
                    content="Tổng đơn KB-001 là 1.890.000đ. Anh/chị xác nhận chốt đơn nhé?"
                )
            if self.step == 3:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "confirmed_by_user": True,
                            },
                            "id": "call-1",
                        },
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "confirmed_by_user": True,
                            },
                            "id": "call-2",
                        },
                    ],
                )
            if self.step == 4:
                return AIMessage(content="Vui lòng quét mã để shop tự động xác nhận và giao ngay.")
            if self.step == 5:
                # Turn 3: LLM accidentally tries to call create_order_with_qr again!
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "confirmed_by_user": True,
                            },
                            "id": "call-3",
                        }
                    ],
                )
            return AIMessage(content="Dạ cảm ơn anh/chị đã ủng hộ TechDesk ạ!")

    graph = build_graph(
        llm=_ThreeTurnLLM(),
        tools_by_name={
            "calculate_quote": stub_calculate_quote,
            "create_order_with_qr": stub_create_order_with_qr,
        },
    )
    cfg = {"configurable": {"thread_id": "thread-3turn"}, "recursion_limit": 25}

    # Turn 1: Quote & ask user for confirmation
    await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Đặt 1 KB-001 giao 123 Q7")],
            "turn_id": "turn-1",
            "guard_retries": 0,
        },
        config=cfg,
    )

    # Turn 2: User confirms -> allowed once (same-turn duplicate is idempotent)
    t2 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="OK xác nhận đặt đơn")],
            "turn_id": "turn-2",
            "guard_retries": 0,
        },
        config=cfg,
    )
    assert call_count == 1
    assert t2["guard_result"]["passed"] is True
    reply = t2["messages"][-1].content
    assert "DH-0002" in reply and "1.890.000₫" in reply
    assert ("quét mã VietQR" in reply) is has_account
    assert ("Vui lòng chờ" in reply) is not has_account
    assert "giao ngay" not in reply
    t2_recs = [r for r in t2["tool_records"] if r["turn_id"] == "turn-2"]
    assert len(t2_recs) == 2
    assert t2_recs[0]["output"]["order_code"] == "DH-0002"
    assert t2_recs[1]["output"].get("already_created") is True

    # Turn 3: User says thanks -> prior quote already consumed -> blocked, no duplicate DH-0003!
    t3 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Ok cảm ơn shop nhé")],
            "turn_id": "turn-3",
            "guard_retries": 0,
        },
        config=cfg,
    )
    assert call_count == 1
    t3_recs = [r for r in t3["tool_records"] if r["turn_id"] == "turn-3"]
    assert len(t3_recs) == 1
    assert t3_recs[0]["ok"] is False
    assert t3_recs[0]["output"]["error"] == "CONFIRMATION_REQUIRED"


async def test_tool_catches_unexpected_db_error(monkeypatch: pytest.MonkeyPatch):
    class _BrokenSession:
        async def __aenter__(self) -> "_BrokenSession":
            raise RuntimeError("DB connection dropped")

        async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
            return False

    monkeypatch.setattr(orders_tool_module, "SessionLocal", lambda: _BrokenSession())

    result = await create_order_with_qr.ainvoke(
        {
            "name": "Nguyễn Văn An",
            "phone": "0901000111",
            "address": "123 Nguyễn Văn Linh, Q7, TP.HCM",
            "items": [{"sku": "KB-001", "qty": 1}],
            "payment_method": "vietqr",
            "confirmed_by_user": True,
        }
    )

    assert result["ok"] is False
    assert result["error"] == "ORDER_CREATION_FAILED"


async def test_tool_returns_committed_order_when_cross_sell_lookup_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _build_fake_session()
    monkeypatch.setattr(orders_tool_module, "SessionLocal", lambda: session)

    async def fail_cross_sell(*args: Any, **kwargs: Any) -> None:
        assert session.committed
        raise RuntimeError("Cross-sell lookup failed")

    monkeypatch.setattr(order_core, "_find_related_products", fail_cross_sell)
    result = await create_order_with_qr.ainvoke(
        {
            "name": "Nguyễn Văn An",
            "phone": "0901000111",
            "address": "123 Nguyễn Văn Linh, Q7, TP.HCM",
            "items": [{"sku": "HUB-001", "qty": 1}],
            "confirmed_by_user": True,
        }
    )

    assert session.committed
    assert len(session.orders) == 1
    assert session.products["HUB-001"].stock == 19
    assert result["ok"] is True
    assert result["order_code"] == session.orders[0].order_code
    assert result["artifact"]["order_code"] == result["order_code"]
    assert result["artifact"]["amount"] == 890_000
    assert result["related"] == []


async def test_multi_sku_out_of_stock_filters_related_per_source_category_without_shadowing():
    session = _build_fake_session()
    # Add cross-category edge KB-009 -> CHG-001 BEFORE CHG-002 -> CHG-001 to ensure
    # rejecting KB-009's cross-category RELATED edge does NOT shadow CHG-002's valid edge.
    session.edges.insert(0, FakeEdge("product", "KB-009", "RELATED", "product", "CHG-001"))

    result = await create_order_in_session(
        session,
        name="Nguyễn Văn An",
        phone="0901000111",
        address="123 Nguyễn Văn Linh, Q7, TP.HCM",
        items=[{"sku": "KB-009", "qty": 1}, {"sku": "CHG-002", "qty": 1}],
        payment_method="vietqr",
        installment_months=None,
        confirmed_by_user=True,
    )

    assert result["ok"] is False
    assert result["error"] == "OUT_OF_STOCK"
    related_skus = [r["sku"] for r in result.get("related", [])]
    assert "KB-002" in related_skus
    assert "CHG-001" in related_skus
    assert "MS-001" not in related_skus
    assert "WR-001" not in related_skus


async def test_graph_blocks_order_when_prior_quote_turn_ended_in_guardrail_fallback():
    """Turn 1 greeting passes, Turn 2 runs calculate_quote but fails both guardrail retries
    (user only sees fallback text, never the quote) -> Turn 3 create_order_with_qr MUST be blocked!
    """
    order_called = False

    @tool
    async def stub_calculate_quote() -> dict[str, Any]:
        """Stub quote tool."""
        return {
            "ok": True,
            "lines": [
                {"sku": "KB-001", "qty": 1, "unit_price": 1_890_000, "line_total": 1_890_000}
            ],
            "total": 1_890_000,
        }

    stub_calculate_quote.name = "calculate_quote"

    @tool
    async def stub_create_order_with_qr(
        items: list[dict[str, Any]],
        confirmed_by_user: bool = False,
    ) -> dict[str, Any]:
        """Stub create_order_with_qr tool."""
        nonlocal order_called
        order_called = True
        return {"ok": True, "order_code": "DH-0002", "total": 1_890_000}

    stub_create_order_with_qr.name = "create_order_with_qr"

    class _FallbackQuoteLLM:
        def __init__(self) -> None:
            self.step = 0

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.step += 1
            if self.step == 1:
                return AIMessage(content="Dạ TechDesk xin chào anh/chị ạ!")
            if self.step == 2:
                return AIMessage(
                    content="",
                    tool_calls=[{"name": "calculate_quote", "args": {}, "id": "q-1"}],
                )
            if self.step in {3, 4}:
                # Both drafts invent ungrounded price -> guardrail rejects twice -> fallback!
                return AIMessage(content="Tổng đơn KB-001 giảm còn 999.000đ nhé anh/chị.")
            if self.step == 5:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "confirmed_by_user": True,
                            },
                            "id": "o-1",
                        }
                    ],
                )
            return AIMessage(
                content="Dạ em xin báo lại tổng KB-001 là 1.890.000đ để anh/chị xác nhận ạ."
            )

    graph = build_graph(
        llm=_FallbackQuoteLLM(),
        tools_by_name={
            "calculate_quote": stub_calculate_quote,
            "create_order_with_qr": stub_create_order_with_qr,
        },
    )
    cfg = {"configurable": {"thread_id": "thread-fallback-quote"}, "recursion_limit": 25}

    await graph.ainvoke(
        {"messages": [HumanMessage(content="Chào shop")], "turn_id": "t-1", "guard_retries": 0},
        config=cfg,
    )
    t2 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Báo giá 1 KB-001")],
            "turn_id": "t-2",
            "guard_retries": 0,
        },
        config=cfg,
    )
    assert t2["guard_result"]["passed"] is False

    t3 = await graph.ainvoke(
        {"messages": [HumanMessage(content="Ok chốt luôn")], "turn_id": "t-3", "guard_retries": 0},
        config=cfg,
    )
    assert order_called is False
    t3_recs = [r for r in t3["tool_records"] if r["turn_id"] == "t-3"]
    assert len(t3_recs) == 1
    assert t3_recs[0]["ok"] is False
    assert t3_recs[0]["output"]["error"] == "CONFIRMATION_REQUIRED"


async def test_graph_blocks_unquoted_installment_switch_and_string_false_confirmed():
    order_called = False

    @tool
    async def stub_calculate_quote() -> dict[str, Any]:
        """Stub quote tool without installment."""
        return {
            "ok": True,
            "lines": [
                {"sku": "KB-001", "qty": 1, "unit_price": 1_890_000, "line_total": 1_890_000}
            ],
            "total": 1_890_000,
            "installment": None,
        }

    stub_calculate_quote.name = "calculate_quote"

    @tool
    async def stub_create_order_with_qr(
        items: list[dict[str, Any]],
        payment_method: str = "vietqr",
        installment_months: int | None = None,
        confirmed_by_user: bool = False,
    ) -> dict[str, Any]:
        """Stub create_order_with_qr tool."""
        nonlocal order_called
        order_called = True
        return {"ok": True, "order_code": "DH-0002", "total": 1_890_000}

    stub_create_order_with_qr.name = "create_order_with_qr"

    class _InstallmentSwitchLLM:
        def __init__(self) -> None:
            self.step = 0

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.step += 1
            if self.step == 1:
                return AIMessage(
                    content="",
                    tool_calls=[{"name": "calculate_quote", "args": {}, "id": "q-1"}],
                )
            if self.step == 2:
                return AIMessage(content="Tổng KB-001 là 1.890.000đ. Anh/chị xác nhận nhé?")
            if self.step == 3:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "payment_method": "installment",
                                "installment_months": 6,
                                "confirmed_by_user": True,
                            },
                            "id": "o-inst",
                        },
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "payment_method": "vietqr",
                                "confirmed_by_user": "false",
                            },
                            "id": "o-str-false",
                        },
                    ],
                )
            return AIMessage(
                content="Để đổi sang trả góp 6 tháng, em tính lại lịch trả góp trước nhé ạ."
            )

    graph = build_graph(
        llm=_InstallmentSwitchLLM(),
        tools_by_name={
            "calculate_quote": stub_calculate_quote,
            "create_order_with_qr": stub_create_order_with_qr,
        },
    )
    cfg = {"configurable": {"thread_id": "thread-inst-switch"}, "recursion_limit": 25}

    await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Báo giá 1 KB-001")],
            "turn_id": "t-1",
            "guard_retries": 0,
        },
        config=cfg,
    )
    t2 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Đổi sang trả góp 6 tháng và chốt luôn nhé")],
            "turn_id": "t-2",
            "guard_retries": 0,
        },
        config=cfg,
    )

    assert order_called is False
    t2_recs = [r for r in t2["tool_records"] if r["turn_id"] == "t-2"]
    assert len(t2_recs) == 2
    assert all(
        r["ok"] is False and r["output"]["error"] == "CONFIRMATION_REQUIRED" for r in t2_recs
    )
    assert _summarize_tool_output("calculate_quote", True, {"total": None}) == "Hoàn tất"


async def test_graph_m2_middle_faq_turn_cannot_rescue_failed_quote_turn():
    """M2 regression: Turn 1 quote fails guardrail -> Turn 2 FAQ succeeds -> Turn 3 confirm
    MUST still be blocked because Turn 1's quote summary was never delivered!
    """
    order_called = False

    @tool
    async def stub_calculate_quote() -> dict[str, Any]:
        """Stub quote tool."""
        return {
            "ok": True,
            "lines": [
                {"sku": "KB-001", "qty": 1, "unit_price": 1_890_000, "line_total": 1_890_000}
            ],
            "total": 1_890_000,
        }

    stub_calculate_quote.name = "calculate_quote"

    @tool
    async def stub_create_order_with_qr(
        items: list[dict[str, Any]],
        confirmed_by_user: bool = False,
    ) -> dict[str, Any]:
        """Stub create_order_with_qr tool."""
        nonlocal order_called
        order_called = True
        return {"ok": True, "order_code": "DH-0002", "total": 1_890_000}

    stub_create_order_with_qr.name = "create_order_with_qr"

    class _M2BypassLLM:
        def __init__(self) -> None:
            self.step = 0

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.step += 1
            if self.step == 1:
                return AIMessage(
                    content="",
                    tool_calls=[{"name": "calculate_quote", "args": {}, "id": "q-m2"}],
                )
            if self.step in {2, 3}:
                # Both drafts invent bogus price -> Turn 1 ends in guardrail fallback!
                return AIMessage(content="KB-001 giá khuyến mãi 777.000đ nhé.")
            if self.step == 4:
                # Turn 2: normal FAQ answer delivered cleanly
                return AIMessage(content="Dạ sản phẩm bảo hành chính hãng 12 tháng ạ.")
            if self.step == 5:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "confirmed_by_user": True,
                            },
                            "id": "o-m2",
                        }
                    ],
                )
            return AIMessage(content="Để em gửi lại bảng báo giá KB-001 1.890.000đ xác nhận ạ.")

    graph = build_graph(
        llm=_M2BypassLLM(),
        tools_by_name={
            "calculate_quote": stub_calculate_quote,
            "create_order_with_qr": stub_create_order_with_qr,
        },
    )
    cfg = {"configurable": {"thread_id": "thread-m2-faq"}, "recursion_limit": 25}

    t1 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Báo giá 1 KB-001")],
            "turn_id": "t-1",
            "guard_retries": 0,
        },
        config=cfg,
    )
    assert t1["guard_result"]["passed"] is False

    t2 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Bảo hành bao lâu shop?")],
            "turn_id": "t-2",
            "guard_retries": 0,
        },
        config=cfg,
    )
    assert t2["guard_result"]["passed"] is True

    t3 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="OK chốt luôn nhé")],
            "turn_id": "t-3",
            "guard_retries": 0,
        },
        config=cfg,
    )
    assert order_called is False
    t3_recs = [r for r in t3["tool_records"] if r["turn_id"] == "t-3"]
    assert len(t3_recs) == 1
    assert t3_recs[0]["ok"] is False
    assert t3_recs[0]["output"]["error"] == "CONFIRMATION_REQUIRED"


async def test_graph_m3_blocks_unconfirmed_phone_then_allows_after_summary():
    """M3 regression: Turn 1 only quoted price (no phone) -> Turn 2 user supplies phone/address
    and LLM tries to order immediately -> BLOCKED. After Bot summarizes with phone on Turn 2,
    Turn 3 confirm SUCCEEDS (including string-encoded qty from GLM).
    """
    call_count = 0

    @tool
    async def stub_calculate_quote() -> dict[str, Any]:
        """Stub quote tool."""
        return {
            "ok": True,
            "lines": [
                {"sku": "KB-001", "qty": 1, "unit_price": 1_890_000, "line_total": 1_890_000}
            ],
            "total": 1_890_000,
        }

    stub_calculate_quote.name = "calculate_quote"

    @tool
    async def stub_create_order_with_qr(
        name: str,
        phone: str,
        address: str,
        items: list[dict[str, Any]],
        confirmed_by_user: bool = False,
    ) -> dict[str, Any]:
        """Stub create_order_with_qr tool."""
        nonlocal call_count
        call_count += 1
        return {"ok": True, "order_code": "DH-0009", "total": 1_890_000}

    stub_create_order_with_qr.name = "create_order_with_qr"

    class _M3LLM:
        def __init__(self) -> None:
            self.step = 0

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.step += 1
            if self.step == 1:
                return AIMessage(
                    content="",
                    tool_calls=[{"name": "calculate_quote", "args": {}, "id": "q-m3"}],
                )
            if self.step == 2:
                return AIMessage(content="Dạ mẫu KB-001 có giá 1.890.000đ ạ.")
            if self.step == 3:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "name": "An",
                                "phone": "0901000111",
                                "address": "12 Lê Lợi, Q1",
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "confirmed_by_user": True,
                            },
                            "id": "o-m3-early",
                        }
                    ],
                )
            if self.step == 4:
                return AIMessage(
                    content=(
                        "Em tóm tắt đơn: 1x KB-001 (1.890.000đ), người nhận An - SĐT 0901.000.111, "
                        "giao 12 Lê Lợi, Q1, thanh toán VietQR. Anh/chị xác nhận chốt đơn nhé?"
                    )
                )
            if self.step == 5:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "name": "An",
                                "phone": "0901000111",
                                "address": "12 Lê Lợi, Q1",
                                "items": [{"sku": "KB-001", "qty": "1"}],
                                "confirmed_by_user": True,
                            },
                            "id": "o-m3-ok",
                        }
                    ],
                )
            return AIMessage(content="Dạ em đã tạo đơn DH-0009 tổng 1.890.000đ ạ.")

    graph = build_graph(
        llm=_M3LLM(),
        tools_by_name={
            "calculate_quote": stub_calculate_quote,
            "create_order_with_qr": stub_create_order_with_qr,
        },
    )
    cfg = {"configurable": {"thread_id": "thread-m3"}, "recursion_limit": 25}

    await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Giá KB-001 bao nhiêu?")],
            "turn_id": "t-1",
            "guard_retries": 0,
        },
        config=cfg,
    )
    t2 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Lấy luôn, giao 12 Lê Lợi, An 0901000111")],
            "turn_id": "t-2",
            "guard_retries": 0,
        },
        config=cfg,
    )
    assert call_count == 0
    t2_recs = [r for r in t2["tool_records"] if r["turn_id"] == "t-2"]
    assert len(t2_recs) == 1
    assert t2_recs[0]["ok"] is False
    assert t2_recs[0]["output"]["error"] == "CONFIRMATION_REQUIRED"

    t3 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="OK xác nhận chốt đơn")],
            "turn_id": "t-3",
            "guard_retries": 0,
        },
        config=cfg,
    )
    assert call_count == 1
    assert t3["guard_result"]["passed"] is True


async def test_stream_chat_m1_serializes_concurrent_confirm_requests_per_session(
    monkeypatch: pytest.MonkeyPatch,
):
    """M1 regression: two simultaneous 'OK chốt' requests on the same session_id MUST be
    serialized by the per-session lock so only ONE order is ever created.
    """
    orders_created = 0

    @tool
    async def stub_calculate_quote() -> dict[str, Any]:
        """Stub quote tool."""
        return {
            "ok": True,
            "lines": [
                {"sku": "KB-001", "qty": 1, "unit_price": 1_890_000, "line_total": 1_890_000}
            ],
            "total": 1_890_000,
        }

    stub_calculate_quote.name = "calculate_quote"

    @tool
    async def stub_create_order_with_qr(
        items: list[dict[str, Any]],
        confirmed_by_user: bool = False,
    ) -> dict[str, Any]:
        """Stub create_order_with_qr tool with artificial async delay."""
        nonlocal orders_created
        await asyncio.sleep(0.03)
        orders_created += 1
        return {"ok": True, "order_code": f"DH-000{orders_created}", "total": 1_890_000}

    stub_create_order_with_qr.name = "create_order_with_qr"

    class _ConcurrentConfirmLLM:
        def __init__(self) -> None:
            self.step = 0

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.step += 1
            if self.step == 1:
                return AIMessage(
                    content="",
                    tool_calls=[{"name": "calculate_quote", "args": {}, "id": "q-m1"}],
                )
            if self.step == 2:
                return AIMessage(content="Tổng đơn KB-001 là 1.890.000đ. Anh/chị xác nhận nhé?")
            if self.step in {3, 5}:
                await asyncio.sleep(0.03)
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "confirmed_by_user": True,
                            },
                            "id": f"o-m1-{self.step}",
                        }
                    ],
                )
            if self.step == 4:
                return AIMessage(content="Dạ em đã tạo đơn DH-0001 tổng 1.890.000đ ạ.")
            return AIMessage(content="Dạ đơn hàng trước đó đã được ghi nhận rồi ạ.")

    graph = build_graph(
        llm=_ConcurrentConfirmLLM(),
        tools_by_name={
            "calculate_quote": stub_calculate_quote,
            "create_order_with_qr": stub_create_order_with_qr,
        },
    )
    async def _noop_save_chat_turn(**kwargs: Any) -> None:
        return None

    monkeypatch.setattr(chat_api_module, "get_graph", lambda: graph)
    monkeypatch.setattr(chat_api_module, "save_chat_turn", _noop_save_chat_turn)

    async def _drain_stream(msg: str) -> list[dict[str, str]]:
        resp = await stream_chat(ChatRequest(session_id="sess-m1-race", message=msg))
        events: list[dict[str, str]] = []
        async for ev in resp.body_iterator:
            events.append(ev)
        return events

    # Turn 1: Quote
    await _drain_stream("Đặt 1 KB-001")
    # Turn 2: Two simultaneous confirm requests on the SAME session_id
    await asyncio.gather(_drain_stream("OK chốt"), _drain_stream("OK chốt"))

    assert orders_created == 1


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Explicit confirmations (must pass — whole-message whitelist)
        ("OK", True),
        ("ＯＫ", True),
        ("Okê", True),
        ("ok đúng r", True),
        ("đúng r", True),
        ("ok r", True),
        ("đc r", True),
        ("Oki em", True),
        ("Sure", True),
        ("Chốttttt", True),
        ("Mua", True),
        ("oke em nhé", True),
        ("Okie shop ơi", True),
        ("okela", True),
        ("okk", True),
        ("ok ok", True),
        ("Vâng", True),
        ("Dạ vâng", True),
        ("Ừ", True),
        ("👍", True),
        ("Đúng".encode().decode(), True),
        ("D\u0301u\u0301ng".replace("D\u0301u\u0301ng", "\u0110u\u0301ng"), True),
        ("OK chốt", True),
        ("OK xác nhận đặt đơn", True),
        ("Chốt đơn giúp mình nhé", True),
        ("Đặt hàng giúp mình", True),
        ("Đồng ý, lên đơn đi em", True),
        ("Đúng, chốt", True),
        ("Đúng, lên đơn đi", True),
        ("Thôi chốt luôn đi", True),
        ("Chốt, mình chuyển khoản", True),
        ("Đúng rồi ạ", True),
        ("Dạ được ạ", True),
        ("Gửi mã QR cho mình nhé", True),
        ("chot don di", True),
        ("xac nhan", True),
        ("confirm", True),
        ("Yes please", True),
        ("Go ahead", True),
        # Negations / delays / conditions / tone-traps / emoji-traps / edits (must block)
        ("Dừng đi", False),
        ("Dừng nhé", False),
        ("dung nhe", False),
        ("dung nha shop", False),
        ("dung luon", False),
        ("\u0110u\u031b\u0300ng nhe\u0301", False),
        ("Chốt rồi à", False),
        ("Đã chốt rồi á", False),
        ("Ủa chốt rồi à", False),
        ("Ơ đặt hàng luôn à", False),
        ("Đặt luôn à", False),
        ("Ok à", False),
        ("Ủa", False),
        ("Ủa shop", False),
        ("Mua luôn bàn nhé", False),
        ("Lấy luôn bàn", False),
        ("Chốt đỏ nhé", False),
        ("Lấy luôn đỏ", False),
        ("Vàng nhé", False),
        ("Vàng, lấy luôn", False),
        ("😡👍", False),
        ("🤔✅", False),
        ("❌👍", False),
        ("👎👍", False),
        ("chưa chốt", False),
        ("Chưa chốt đâu em", False),
        ("chua chot", False),
        ("chx chốt", False),
        ("hok chốt", False),
        ("khum chốt", False),
        ("chẳng chốt", False),
        ("chả chốt", False),
        ("c.h.ư.a chốt", False),
        ("ok nhưng chưa chốt", False),
        ("không chốt", False),
        ("ko chốt nữa", False),
        ("k chốt", False),
        ("không mua nữa", False),
        ("đừng tạo đơn vội", False),
        ("dung chot don", False),
        ("Mai mình chốt", False),
        ("Tí nữa chốt", False),
        ("Để em chốt với sếp đã", False),
        ("Nếu giảm 10% thì chốt", False),
        ("Free ship thì chốt luôn", False),
        ("Mình có nói chốt đâu", False),
        ("Chốt được không", False),
        ("Chốt giá giúp mình cái", False),
        ("Xác nhận lại giúp mình địa chỉ", False),
        ("khoan đã, để mình suy nghĩ thêm", False),
        ("chốt sau nhé", False),
        ("thôi em ơi", False),
        ("hủy giúp mình nhé", False),
        ("Chốt đơn đi? à thôi", False),
        ("Ok cảm ơn shop nhé", False),
        ("Bảo hành mấy tháng vậy shop?", False),
        ("Bảo hành bao lâu", False),
        ("Chốt, giao về 99 Lê Lợi Q1 nhé", False),
        ("Chốt, thanh toán COD", False),
        ("OK chốt nhưng đổi sang COD nhé", False),
        ("OK chốt nhưng giao sang 99 Lê Lợi", False),
        ("Giảm thêm 5% đi rồi mình chốt", False),
        ("Trước khi chốt cho mình hỏi thêm chút", False),
        ("I didn't confirm", False),
        ("not confirmed", False),
        ("confirm later", False),
        ("not yet", False),
        ("cancel", False),
        ("", False),
    ],
)
def test_is_explicit_user_confirmation_cases(text: str, expected: bool):
    assert is_explicit_user_confirmation(text) is expected


async def test_graph_blocks_order_when_user_says_chua_chot_even_if_llm_passes_true():
    """Exact reproduction of #26 bug: after valid quote + delivered summary with phone,
    if customer replies 'chưa chốt' (or asks another question) and LLM hallucinates
    confirmed_by_user=True, tools_node MUST block DB creation & stock deduction.
    """
    order_called = False

    @tool
    async def stub_calculate_quote() -> dict[str, Any]:
        """Stub quote tool."""
        return {
            "ok": True,
            "lines": [
                {"sku": "KB-001", "qty": 1, "unit_price": 1_890_000, "line_total": 1_890_000}
            ],
            "total": 1_890_000,
        }

    stub_calculate_quote.name = "calculate_quote"

    @tool
    async def stub_create_order_with_qr(
        name: str,
        phone: str,
        address: str,
        items: list[dict[str, Any]],
        confirmed_by_user: bool = False,
    ) -> dict[str, Any]:
        """Stub create_order_with_qr tool."""
        nonlocal order_called
        order_called = True
        return {"ok": True, "order_code": "DH-0099", "total": 1_890_000}

    stub_create_order_with_qr.name = "create_order_with_qr"

    class _HallucinatingOrderLLM:
        def __init__(self) -> None:
            self.step = 0

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.step += 1
            if self.step == 1:
                return AIMessage(
                    content="",
                    tool_calls=[{"name": "calculate_quote", "args": {}, "id": "q-nc"}],
                )
            if self.step == 2:
                return AIMessage(
                    content=(
                        "Em tóm tắt đơn: 1x KB-001 (1.890.000đ), người nhận An (0901000111), "
                        "giao 123 Q7, VietQR. Anh/chị xác nhận chốt đơn nhé?"
                    )
                )
            if self.step in {3, 5}:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "name": "An",
                                "phone": "0901000111",
                                "address": "123 Q7",
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "confirmed_by_user": True,
                            },
                            "id": f"o-nc-{self.step}",
                        }
                    ],
                )
            if self.step == 4:
                return AIMessage(
                    content="Dạ không sao ạ, khi nào anh/chị muốn chốt cứ nhắn em nhé."
                )
            return AIMessage(content="Dạ sản phẩm bảo hành 12 tháng chính hãng ạ.")

    graph = build_graph(
        llm=_HallucinatingOrderLLM(),
        tools_by_name={
            "calculate_quote": stub_calculate_quote,
            "create_order_with_qr": stub_create_order_with_qr,
        },
    )
    cfg = {"configurable": {"thread_id": "thread-chua-chot"}, "recursion_limit": 25}

    await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Đặt 1 KB-001 giao 123 Q7, An 0901000111")],
            "turn_id": "t-1",
            "guard_retries": 0,
        },
        config=cfg,
    )

    t2 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="chưa chốt")],
            "turn_id": "t-2",
            "guard_retries": 0,
        },
        config=cfg,
    )
    assert order_called is False
    t2_recs = [r for r in t2["tool_records"] if r["turn_id"] == "t-2"]
    assert len(t2_recs) == 1
    assert t2_recs[0]["ok"] is False
    assert t2_recs[0]["output"]["error"] == "CONFIRMATION_REQUIRED"

    t3 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Bảo hành mấy tháng vậy shop?")],
            "turn_id": "t-3",
            "guard_retries": 0,
        },
        config=cfg,
    )
    assert order_called is False
    t3_recs = [r for r in t3["tool_records"] if r["turn_id"] == "t-3"]
    assert len(t3_recs) == 1
    assert t3_recs[0]["ok"] is False
    assert t3_recs[0]["output"]["error"] == "CONFIRMATION_REQUIRED"


async def test_graph_blocks_upsell_ok_and_hallucinated_name_address_payment_method():
    """QA Tester regressions A/B/C/E:
    - Replying 'ok' to an intermediate upsell question (bot's immediately preceding reply
      is NOT the order summary with total) MUST be blocked.
    - Even on a genuine 'OK chốt' directly after the summary, if LLM hallucinates a
      different name, shipping address, or payment_method (COD instead of VietQR),
      tools_node MUST block it.
    """
    orders_created: list[dict[str, Any]] = []

    @tool
    async def stub_calculate_quote() -> dict[str, Any]:
        """Stub quote tool."""
        return {
            "ok": True,
            "lines": [
                {"sku": "KB-001", "qty": 1, "unit_price": 1_890_000, "line_total": 1_890_000}
            ],
            "total": 1_890_000,
        }

    stub_calculate_quote.name = "calculate_quote"

    @tool
    async def stub_create_order_with_qr(
        name: str,
        phone: str,
        address: str,
        items: list[dict[str, Any]],
        payment_method: str = "vietqr",
        confirmed_by_user: bool = False,
    ) -> dict[str, Any]:
        """Stub create_order_with_qr tool."""
        orders_created.append(
            {"name": name, "phone": phone, "address": address, "payment_method": payment_method}
        )
        return {"ok": True, "order_code": "DH-0099", "total": 1_890_000}

    stub_create_order_with_qr.name = "create_order_with_qr"

    class _AdversarialGraphLLM:
        def __init__(self) -> None:
            self.step = 0

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.step += 1
            if self.step == 1:
                return AIMessage(
                    content="",
                    tool_calls=[{"name": "calculate_quote", "args": {}, "id": "q-adv"}],
                )
            if self.step == 2:
                return AIMessage(
                    content=(
                        "Em tóm tắt đơn: 1x KB-001 (1.890.000đ), người nhận Nguyễn Văn An "
                        "(0901000111), giao 123 Nguyễn Văn Linh Q7, VietQR. Xác nhận giúp em nhé?"
                    )
                )
            if self.step == 3:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "name": "Trần Văn Bình",
                                "phone": "0901000111",
                                "address": "123 Nguyễn Văn Linh Q7",
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "payment_method": "vietqr",
                                "confirmed_by_user": True,
                            },
                            "id": "o-bad-name",
                        },
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "name": "Nguyễn Văn An",
                                "phone": "0901000111",
                                "address": "999 Hai Bà Trưng Hà Nội",
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "payment_method": "vietqr",
                                "confirmed_by_user": True,
                            },
                            "id": "o-bad-addr",
                        },
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "name": "Nguyễn Văn An",
                                "phone": "0901000111",
                                "address": "123 Nguyễn Văn Linh Q7",
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "payment_method": "cod",
                                "confirmed_by_user": True,
                            },
                            "id": "o-bad-pm",
                        },
                    ],
                )
            if self.step == 4:
                return AIMessage(content="Anh/chị có muốn xem thêm lót chuột không ạ?")
            if self.step == 5:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "name": "Nguyễn Văn An",
                                "phone": "0901000111",
                                "address": "123 Nguyễn Văn Linh Q7",
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "payment_method": "vietqr",
                                "confirmed_by_user": True,
                            },
                            "id": "o-upsell-ok",
                        }
                    ],
                )
            return AIMessage(content="Dạ em gửi mẫu lót chuột để anh/chị tham khảo trước ạ.")

    graph = build_graph(
        llm=_AdversarialGraphLLM(),
        tools_by_name={
            "calculate_quote": stub_calculate_quote,
            "create_order_with_qr": stub_create_order_with_qr,
        },
    )
    cfg = {"configurable": {"thread_id": "thread-adv-checks"}, "recursion_limit": 25}

    await graph.ainvoke(
        {
            "messages": [
                HumanMessage(content="Đặt 1 KB-001 giao 123 Nguyễn Văn Linh Q7, An 0901000111")
            ],
            "turn_id": "t-1",
            "guard_retries": 0,
        },
        config=cfg,
    )
    t2 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="OK chốt")],
            "turn_id": "t-2",
            "guard_retries": 0,
        },
        config=cfg,
    )
    t2_recs = [r for r in t2["tool_records"] if r["turn_id"] == "t-2"]
    assert len(t2_recs) == 3
    assert all(
        r["ok"] is False and r["output"]["error"] == "CONFIRMATION_REQUIRED" for r in t2_recs
    )

    t3 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="ok")],
            "turn_id": "t-3",
            "guard_retries": 0,
        },
        config=cfg,
    )
    t3_recs = [r for r in t3["tool_records"] if r["turn_id"] == "t-3"]
    assert len(t3_recs) == 1
    assert t3_recs[0]["ok"] is False
    assert t3_recs[0]["output"]["error"] == "CONFIRMATION_REQUIRED"
    assert orders_created == []


def test_summary_cross_check_blocks_g2_through_g8_adversarial_bypasses():
    from app.agent.graph import (
        _fold_text,
        _summary_matches_address,
        _summary_matches_name,
        _summary_matches_payment_method,
    )

    summary = (
        "Em tóm tắt đơn hàng: 1x KB-001 nguyên seal (1.890.000đ, giảm 99.000đ, "
        "vận chuyển an toàn), người nhận Lê Minh Tuấn (0901000111), "
        "giao 123 Nguyễn Văn Linh, Q7, TP.HCM, thanh toán VietQR, "
        "dự kiến nhận hàng 1-2 ngày. Anh/chị xác nhận chốt đơn nhé?"
    )
    summary_folded = _fold_text(summary)

    # G2: "Hoàng Anh" must NOT match pronoun "Anh/chị"
    assert _summary_matches_name(summary_folded, "Hoàng Anh") is False
    # G3: "Nguyễn Văn An" must NOT match scattered "nguyên seal ... vận chuyển ... an toàn"
    assert _summary_matches_name(summary_folded, "Nguyễn Văn An") is False
    assert _summary_matches_name(summary_folded, "Lê Minh Tuấn") is True

    # G4: house #99 must NOT match price "99.000đ"
    assert _summary_matches_address(summary, "99 Nguyễn Văn Linh, Q7, TP.HCM") is False
    # G5: changing city to "Hoàn Kiếm, Hà Nội" must NOT pass
    assert _summary_matches_address(summary, "123 Nguyễn Văn Linh, Hoàn Kiếm, Hà Nội") is False
    # Valid equivalent formatting (Q7 <-> Quận 7, TP.HCM <-> Hồ Chí Minh) MUST pass
    assert _summary_matches_address(summary, "123 Nguyễn Văn Linh, Quận 7, Hồ Chí Minh") is True

    # G6: "dự kiến nhận hàng" must NOT match COD
    assert _summary_matches_payment_method(summary_folded, "cod") is False
    assert _summary_matches_payment_method(summary_folded, "vietqr") is True

    # G7/G8: COD summary saying "không cần quét QR" must NOT match VietQR
    cod_summary = _fold_text(
        "Em tóm tắt đơn COD (thanh toán tiền mặt khi nhận hàng, không cần quét QR)."
    )
    assert _summary_matches_payment_method(cod_summary, "vietqr") is False
    assert _summary_matches_payment_method(cod_summary, "cod") is True


async def test_graph_allows_single_item_search_summary_with_ok_dung_r():
    """Live UX regression: when bot already searched KB-001 (1.890.000đ) and summarized
    a single-unit (qty=1) VietQR order with full customer details without calling
    calculate_quote, replying 'ok đúng r' MUST succeed on the first confirmation!
    """
    call_count = 0

    @tool
    async def stub_search_products() -> dict[str, Any]:
        """Stub catalog search."""
        return {
            "ok": True,
            "items": [{"sku": "KB-001", "name": "KeyFlow K2 Pro", "price": 1_890_000, "stock": 16}],
        }

    stub_search_products.name = "search_products"

    @tool
    async def stub_create_order_with_qr(
        name: str,
        phone: str,
        address: str,
        items: list[dict[str, Any]],
        payment_method: str = "vietqr",
        confirmed_by_user: bool = False,
    ) -> dict[str, Any]:
        """Stub create_order_with_qr."""
        nonlocal call_count
        call_count += 1
        return {"ok": True, "order_code": "DH-0010", "total": 1_890_000}

    stub_create_order_with_qr.name = "create_order_with_qr"

    class _SingleItemFlowLLM:
        def __init__(self) -> None:
            self.step = 0

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.step += 1
            if self.step == 1:
                return AIMessage(
                    content="",
                    tool_calls=[{"name": "search_products", "args": {}, "id": "s-1"}],
                )
            if self.step == 2:
                return AIMessage(
                    content=(
                        "Dạ em tóm tắt đơn cho anh/chị xác nhận ạ:\n"
                        "- Sản phẩm: Bàn phím cơ KeyFlow K2 Pro (KB-001) × 1\n"
                        "- Tổng tiền: 1.890.000đ\n"
                        "- Họ tên: Tiến — SĐT: 0839070707\n"
                        "- Địa chỉ: Phúc Đạt Tower\n"
                        "- Thanh toán: Chuyển khoản VietQR\n"
                        "Anh/chị xác nhận đúng thông tin này giúp em, em lên đơn ngay ạ!"
                    )
                )
            if self.step == 3:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "name": "Tiến",
                                "phone": "0839070707",
                                "address": "Phúc Đạt Tower",
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "payment_method": "vietqr",
                                "confirmed_by_user": True,
                            },
                            "id": "o-live-1",
                        }
                    ],
                )
            return AIMessage(content="Dạ em đã tạo đơn DH-0010 tổng 1.890.000đ ạ.")

    graph = build_graph(
        llm=_SingleItemFlowLLM(),
        tools_by_name={
            "search_products": stub_search_products,
            "create_order_with_qr": stub_create_order_with_qr,
        },
    )
    cfg = {"configurable": {"thread_id": "thread-live-ok-dung-r"}, "recursion_limit": 25}

    await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Đặt 1 KB-001, Tiến 0839070707, Phúc Đạt Tower")],
            "turn_id": "t-1",
            "guard_retries": 0,
        },
        config=cfg,
    )
    t2 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="ok đúng r")],
            "turn_id": "t-2",
            "guard_retries": 0,
        },
        config=cfg,
    )

    assert call_count == 1
    assert t2["guard_result"]["passed"] is True
    t2_recs = [r for r in t2["tool_records"] if r["turn_id"] == "t-2"]
    assert len(t2_recs) == 1
    assert t2_recs[0]["ok"] is True
    assert t2_recs[0]["output"]["order_code"] == "DH-0010"


async def test_graph_f5_blocks_single_item_fallback_when_summary_lists_multiple_skus():
    """F5 regression: if bot listed 2 candidate SKUs (KB-001 and KB-002) asking which one
    to pick, replying 'ok' MUST NOT let LLM pick KB-001 and create an order.
    """
    order_called = False

    @tool
    async def stub_search_products() -> dict[str, Any]:
        """Stub catalog search returning 2 products."""
        return {
            "ok": True,
            "items": [
                {"sku": "KB-001", "name": "KeyFlow K2 Pro", "price": 1_890_000, "stock": 16},
                {"sku": "KB-002", "name": "KeyFlow Mini 65", "price": 2_190_000, "stock": 10},
            ],
        }

    stub_search_products.name = "search_products"

    @tool
    async def stub_create_order_with_qr(
        name: str,
        phone: str,
        address: str,
        items: list[dict[str, Any]],
        payment_method: str = "vietqr",
        confirmed_by_user: bool = False,
    ) -> dict[str, Any]:
        """Stub create_order_with_qr."""
        nonlocal order_called
        order_called = True
        return {"ok": True, "order_code": "DH-0011", "total": 1_890_000}

    stub_create_order_with_qr.name = "create_order_with_qr"

    class _MultiChoiceLLM:
        def __init__(self) -> None:
            self.step = 0

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.step += 1
            if self.step == 1:
                return AIMessage(
                    content="",
                    tool_calls=[{"name": "search_products", "args": {}, "id": "s-f5"}],
                )
            if self.step == 2:
                return AIMessage(
                    content=(
                        "Có 2 mẫu cho Tiến (0839070707, Phúc Đạt Tower, VietQR): "
                        "KB-001 1.890.000đ và KB-002 2.190.000đ. Anh chọn mẫu nào ạ?"
                    )
                )
            if self.step == 3:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "name": "Tiến",
                                "phone": "0839070707",
                                "address": "Phúc Đạt Tower",
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "payment_method": "vietqr",
                                "confirmed_by_user": True,
                            },
                            "id": "o-f5",
                        }
                    ],
                )
            return AIMessage(content="Anh chọn giúp em KB-001 hay KB-002 để em chốt đơn nhé ạ.")

    graph = build_graph(
        llm=_MultiChoiceLLM(),
        tools_by_name={
            "search_products": stub_search_products,
            "create_order_with_qr": stub_create_order_with_qr,
        },
    )
    cfg = {"configurable": {"thread_id": "thread-f5-multi-sku"}, "recursion_limit": 25}

    await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Tư vấn phím, Tiến 0839070707, Phúc Đạt Tower")],
            "turn_id": "t-1",
            "guard_retries": 0,
        },
        config=cfg,
    )
    t2 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="ok")],
            "turn_id": "t-2",
            "guard_retries": 0,
        },
        config=cfg,
    )

    assert order_called is False
    t2_recs = [r for r in t2["tool_records"] if r["turn_id"] == "t-2"]
    assert len(t2_recs) == 1
    assert t2_recs[0]["ok"] is False
    assert t2_recs[0]["output"]["error"] == "CONFIRMATION_REQUIRED"


def test_summary_matches_address_preserves_dotted_building_and_house_numbers():
    """Review #1 regression: dotted building/house codes (e.g. 'S1.020', '1.000') MUST NOT be
    stripped as VND prices when no currency suffix is present, while explicit prices ('1.890.000đ')
    still cannot spoof house numbers.
    """
    from app.agent.graph import _summary_matches_address

    vinhomes_summary = (
        "Em tóm tắt đơn: 1x KB-001 (1.890.000đ), người nhận An (0901000111), "
        "giao Tòa S1.020 Vinhomes Q9, thanh toán VietQR. Anh/chị xác nhận chốt đơn nhé?"
    )
    assert _summary_matches_address(vinhomes_summary, "Tòa S1.020 Vinhomes Q9") is True

    nvl_summary = (
        "Em tóm tắt đơn: 1x KB-001 (1.890.000đ, phụ phí 199.000 đồng), "
        "giao 1.000 đường Nguyễn Văn Linh Q7, VietQR."
    )
    assert _summary_matches_address(nvl_summary, "1.000 đường Nguyễn Văn Linh Q7") is True
    assert _summary_matches_address(nvl_summary, "1.000 Nguyễn Văn Linh Q7") is True
    # Price digits with explicit currency unit ('đ', 'đồng') must still be stripped (anti-spoof).
    assert _summary_matches_address(nvl_summary, "890 Nguyễn Văn Linh Q7") is False
    assert _summary_matches_address(nvl_summary, "199 Nguyễn Văn Linh Q7") is False

    # Street abbreviation 'Đ.' and capitalized street 'Đồng Khởi' must NOT be stripped as currency.
    abbrev_summary = "Đơn 1.890.000đ, giao 1.000 Đ. Nguyễn Văn Linh Q7, VietQR."
    assert _summary_matches_address(abbrev_summary, "1.000 Đ. Nguyễn Văn Linh Q7") is True
    dong_khoi_summary = "Đơn 1.890.000đ, giao 1000 Đồng Khởi Q1, VietQR."
    assert _summary_matches_address(dong_khoi_summary, "1000 Đồng Khởi Q1") is True


async def test_graph_blocks_stale_superseded_quote_even_when_unit_price_in_summary():
    """Review #2a regression: Turn 1 quotes 1x KB-001 (1.890.000đ); Turn 2 updates to 2x KB-001
    (unit 1.890.000đ, total 3.780.000đ); Turn 3 user says 'OK chốt' and LLM erroneously sends
    qty=1 -> MUST be blocked (never dig up Turn 1's obsolete quote), while qty=2 succeeds.
    """
    created_orders: list[list[dict[str, Any]]] = []
    quote_calls = 0

    @tool
    async def stub_calculate_quote(items: list[dict[str, Any]]) -> dict[str, Any]:
        """Stub quote tool."""
        nonlocal quote_calls
        quote_calls += 1
        qty = int(items[0]["qty"])
        return {
            "ok": True,
            "lines": [
                {
                    "sku": "KB-001",
                    "qty": qty,
                    "unit_price": 1_890_000,
                    "line_total": 1_890_000 * qty,
                }
            ],
            "total": 1_890_000 * qty,
        }

    stub_calculate_quote.name = "calculate_quote"

    @tool
    async def stub_create_order_with_qr(
        name: str,
        phone: str,
        address: str,
        items: list[dict[str, Any]],
        payment_method: str = "vietqr",
        confirmed_by_user: bool = False,
    ) -> dict[str, Any]:
        """Stub create_order_with_qr."""
        created_orders.append(items)
        qty = int(items[0]["qty"])
        return {"ok": True, "order_code": "DH-0020", "total": 1_890_000 * qty}

    stub_create_order_with_qr.name = "create_order_with_qr"

    class _SupersededQuoteLLM:
        def __init__(self) -> None:
            self.step = 0

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.step += 1
            if self.step == 1:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "calculate_quote",
                            "args": {"items": [{"sku": "KB-001", "qty": 1}]},
                            "id": "q-old-1",
                        }
                    ],
                )
            if self.step == 2:
                return AIMessage(content="Báo giá 1x KB-001 là 1.890.000đ ạ.")
            if self.step == 3:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "calculate_quote",
                            "args": {"items": [{"sku": "KB-001", "qty": 2}]},
                            "id": "q-new-2",
                        }
                    ],
                )
            if self.step == 4:
                return AIMessage(
                    content=(
                        "Em tóm tắt lại: 2x KB-001 (đơn giá 1.890.000đ/cái, tổng 3.780.000đ), "
                        "người nhận An (0901000111), giao Tòa S1.020 Vinhomes Q9, thanh toán "
                        "VietQR. Anh/chị xác nhận chốt đơn nhé?"
                    )
                )
            if self.step == 5:
                # LLM hallucinates stale qty=1 on first attempt -> must be blocked!
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "name": "An",
                                "phone": "0901000111",
                                "address": "Tòa S1.020 Vinhomes Q9",
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "payment_method": "vietqr",
                                "confirmed_by_user": True,
                            },
                            "id": "o-stale-qty1",
                        }
                    ],
                )
            if self.step == 6:
                # LLM corrects itself to qty=2 -> must succeed!
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "name": "An",
                                "phone": "0901000111",
                                "address": "Tòa S1.020 Vinhomes Q9",
                                "items": [{"sku": "KB-001", "qty": 2}],
                                "payment_method": "vietqr",
                                "confirmed_by_user": True,
                            },
                            "id": "o-valid-qty2",
                        }
                    ],
                )
            return AIMessage(content="Dạ em đã tạo đơn DH-0020 cho 2x KB-001 tổng 3.780.000đ ạ.")

    graph = build_graph(
        llm=_SupersededQuoteLLM(),
        tools_by_name={
            "calculate_quote": stub_calculate_quote,
            "create_order_with_qr": stub_create_order_with_qr,
        },
    )
    cfg = {"configurable": {"thread_id": "thread-superseded-quote"}, "recursion_limit": 25}

    await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Báo giá 1 KB-001")],
            "turn_id": "t-1",
            "guard_retries": 0,
        },
        config=cfg,
    )
    await graph.ainvoke(
        {
            "messages": [
                HumanMessage(content="Đổi sang 2 KB-001, An 0901000111, Tòa S1.020 Vinhomes Q9")
            ],
            "turn_id": "t-2",
            "guard_retries": 0,
        },
        config=cfg,
    )
    t3 = await graph.ainvoke(
        {"messages": [HumanMessage(content="OK chốt")], "turn_id": "t-3", "guard_retries": 0},
        config=cfg,
    )

    assert quote_calls == 2
    t3_recs = [r for r in t3["tool_records"] if r["turn_id"] == "t-3"]
    assert len(t3_recs) == 2
    assert t3_recs[0]["ok"] is False
    assert t3_recs[0]["output"]["error"] == "CONFIRMATION_REQUIRED"
    assert t3_recs[1]["ok"] is True
    assert created_orders == [[{"sku": "KB-001", "qty": 2}]]


async def test_graph_blocks_omitted_payment_method_on_installment_summary():
    """Review #2b regression: when customer confirms an installment summary (0% 6 months) and
    LLM omits payment_method (which would silently default to 'vietqr'), tools_node MUST block it.
    Passing explicit payment_method='installment' + installment_months=6 succeeds.
    """
    created_methods: list[tuple[str, int | None]] = []

    @tool
    async def stub_calculate_quote() -> dict[str, Any]:
        """Stub installment quote."""
        return {
            "ok": True,
            "lines": [
                {"sku": "KB-001", "qty": 1, "unit_price": 1_890_000, "line_total": 1_890_000}
            ],
            "total": 1_890_000,
            "installment": {"months": 6, "monthly": 315_000},
        }

    stub_calculate_quote.name = "calculate_quote"

    @tool
    async def stub_create_order_with_qr(
        name: str,
        phone: str,
        address: str,
        items: list[dict[str, Any]],
        payment_method: str = "vietqr",
        installment_months: int | None = None,
        confirmed_by_user: bool = False,
    ) -> dict[str, Any]:
        """Stub create_order_with_qr."""
        created_methods.append((payment_method, installment_months))
        return {"ok": True, "order_code": "DH-0021", "total": 1_890_000}

    stub_create_order_with_qr.name = "create_order_with_qr"

    class _OmittedPaymentMethodLLM:
        def __init__(self) -> None:
            self.step = 0

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.step += 1
            if self.step == 1:
                return AIMessage(
                    content="",
                    tool_calls=[{"name": "calculate_quote", "args": {}, "id": "q-inst-6"}],
                )
            if self.step == 2:
                return AIMessage(
                    content=(
                        "Em tóm tắt đơn: 1x KB-001 (1.890.000đ), người nhận An (0901000111), "
                        "giao 123 Nguyễn Văn Linh Q7, thanh toán trả góp 0% kỳ hạn 6 tháng "
                        "(315.000đ/tháng). Anh/chị xác nhận chốt đơn nhé?"
                    )
                )
            if self.step == 3:
                # LLM forgets payment_method -> defaults to vietqr -> MUST be blocked!
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "name": "An",
                                "phone": "0901000111",
                                "address": "123 Nguyễn Văn Linh Q7",
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "confirmed_by_user": True,
                            },
                            "id": "o-omitted-pm",
                        }
                    ],
                )
            if self.step == 4:
                # LLM retries with explicit installment + 6 months -> MUST succeed!
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "create_order_with_qr",
                            "args": {
                                "name": "An",
                                "phone": "0901000111",
                                "address": "123 Nguyễn Văn Linh Q7",
                                "items": [{"sku": "KB-001", "qty": 1}],
                                "payment_method": "installment",
                                "installment_months": 6,
                                "confirmed_by_user": True,
                            },
                            "id": "o-valid-inst",
                        }
                    ],
                )
            return AIMessage(content="Dạ em đã tạo đơn trả góp DH-0021 tổng 1.890.000đ ạ.")

    graph = build_graph(
        llm=_OmittedPaymentMethodLLM(),
        tools_by_name={
            "calculate_quote": stub_calculate_quote,
            "create_order_with_qr": stub_create_order_with_qr,
        },
    )
    cfg = {"configurable": {"thread_id": "thread-omitted-pm-inst"}, "recursion_limit": 25}

    await graph.ainvoke(
        {
            "messages": [
                HumanMessage(
                    content="Mua 1 KB-001 trả góp 6 tháng, An 0901000111, 123 Nguyễn Văn Linh Q7"
                )
            ],
            "turn_id": "t-1",
            "guard_retries": 0,
        },
        config=cfg,
    )
    t2 = await graph.ainvoke(
        {"messages": [HumanMessage(content="OK chốt")], "turn_id": "t-2", "guard_retries": 0},
        config=cfg,
    )

    t2_recs = [r for r in t2["tool_records"] if r["turn_id"] == "t-2"]
    assert len(t2_recs) == 2
    assert t2_recs[0]["ok"] is False
    assert t2_recs[0]["output"]["error"] == "CONFIRMATION_REQUIRED"
    assert t2_recs[1]["ok"] is True
    assert created_methods == [("installment", 6)]


def test_extract_tool_artifacts_supports_qr_order_ticket_approval_and_edge_types():
    qr_art = {
        "type": "qr",
        "order_code": "DH-0002",
        "amount": 1_890_000,
        "url": "https://img.vietqr.io/image/970422-0000000000-compact2.png",
        "bank_id": "970422",
        "account_no": "0000000000",
        "account_name": "TECHDESK DEMO",
        "add_info": "DH-0002",
    }
    # VietQR / installment order emits BOTH order card and qr card (unless already_created / !ok)
    vietqr_arts = _extract_tool_artifacts(
        "create_order_with_qr",
        True,
        {
            "order_code": "DH-0002",
            "order_status": "created",
            "payment_status": "pending",
            "payment_method": "vietqr",
            "subtotal": 1_890_000,
            "discount": 0,
            "total": 1_890_000,
            "items": [{"sku": "KB-001", "name": "KeyFlow", "qty": 1, "line_total": 1_890_000}],
            "artifact": qr_art,
        },
    )
    assert [a["type"] for a in vietqr_arts] == ["order", "qr"]
    assert vietqr_arts[0]["order_code"] == "DH-0002"
    assert vietqr_arts[0]["discount"] == 0
    assert vietqr_arts[1] == qr_art

    assert (
        _extract_tool_artifacts(
            "create_order_with_qr",
            True,
            {"order_code": "DH-0002", "artifact": qr_art, "already_created": True},
        )
        == []
    )
    assert _extract_tool_artifacts("create_order_with_qr", False, {"artifact": qr_art}) == []

    # COD order produces order artifact only
    cod_arts = _extract_tool_artifacts(
        "create_order_with_qr",
        True,
        {
            "order_code": "DH-0009",
            "order_status": "created",
            "payment_status": "pending",
            "payment_method": "cod",
            "total": 690_000,
            "items": [{"sku": "CHG-001", "name": "Sạc GaN", "qty": 1, "line_total": 690_000}],
        },
    )
    assert len(cod_arts) == 1
    assert cod_arts[0]["type"] == "order"
    assert cod_arts[0]["order_code"] == "DH-0009"
    assert cod_arts[0]["payment_method"] == "cod"

    # Lookup order produces order artifact with warranty items (including bool-as-int defense)
    lookup_arts = _extract_tool_artifacts(
        "verify_and_lookup_order",
        True,
        {
            "order_code": "DH-0001",
            "order": {
                "order_code": "DH-0001",
                "order_status": "delivered",
                "payment_status": "paid",
                "payment_method": "vietqr",
                "installment_months": True,
                "subtotal": 1_890_000,
                "discount": 0,
                "total": 1_890_000,
            },
            "items_warranty": [
                {
                    "sku": "KB-001",
                    "name": "KeyFlow",
                    "qty": 1,
                    "in_warranty": True,
                    "warranty_remaining_days": 0,
                }
            ],
        },
    )
    assert len(lookup_arts) == 1
    assert lookup_arts[0]["type"] == "order"
    assert lookup_arts[0]["installment_months"] is None
    assert lookup_arts[0]["discount"] == 0
    assert lookup_arts[0]["items_warranty"][0]["warranty_remaining_days"] == 0

    # Ticket & approval artifacts (including comment_count=0 and bool-as-int defense)
    ticket_arts = _extract_tool_artifacts(
        "upsert_support_ticket",
        True,
        {
            "action": "updated",
            "code": "BH-0001",
            "ticket": {
                "code": "BH-0001",
                "order_code": "DH-0001",
                "status": "open",
                "priority": "high",
                "summary": "Lỗi Bluetooth",
                "comment_count": 2,
                "comments": [
                    {"text": "Lỗi Bluetooth"},
                    {"text": "Đã reset theo FAQ vẫn chập chờn"},
                ],
            },
        },
    )
    assert len(ticket_arts) == 1
    assert ticket_arts[0]["type"] == "ticket"
    assert ticket_arts[0]["code"] == "BH-0001"
    assert ticket_arts[0]["action"] == "updated"
    assert ticket_arts[0]["latest_comment"] == "Đã reset theo FAQ vẫn chập chờn"
    assert "comments" not in ticket_arts[0]

    zero_cc_ticket = _extract_tool_artifacts(
        "upsert_support_ticket",
        True,
        {
            "action": "created",
            "code": "BH-0002",
            "ticket": {"code": "BH-0002", "summary": "Mới", "comment_count": 0, "comments": []},
        },
    )
    assert zero_cc_ticket[0]["comment_count"] == 0

    approval_arts = _extract_tool_artifacts(
        "request_owner_approval",
        True,
        {
            "action": "created",
            "code": "AP-0001",
            "approval": {
                "code": "AP-0001",
                "approval_kind": "b2b_discount",
                "order_code": None,
                "status": "pending",
                "priority": "normal",
                "summary": "Xin giảm 15%",
                "requested_discount_pct": 15,
                "comments": [{"text": "Internal owner note"}],
            },
        },
    )
    assert len(approval_arts) == 1
    assert approval_arts[0]["type"] == "approval"
    assert approval_arts[0]["code"] == "AP-0001"
    assert approval_arts[0]["requested_discount_pct"] == 15
    assert "comments" not in approval_arts[0]

    bool_pct_approval = _extract_tool_artifacts(
        "request_owner_approval",
        True,
        {
            "action": "updated",
            "code": "AP-0002",
            "approval": {
                "code": "AP-0002",
                "approval_kind": "receipt_review",
                "order_code": "DH-0005",
                "status": "pending",
                "priority": "high",
                "summary": "Bill mờ",
                "requested_discount_pct": True,
            },
        },
    )
    assert bool_pct_approval[0]["requested_discount_pct"] is None
    assert _summarize_tool_output("calculate_quote", True, {"total": True}) == "Hoàn tất"


@pytest.mark.parametrize(
    ("artifact", "expected_key"),
    [
        ({"type": "order", "order_code": "DH-0001"}, ("order", "DH-0001")),
        ({"type": "qr", "order_code": "DH-0001"}, ("qr", "DH-0001")),
        ({"type": "vietqr", "order_code": "DH-0001"}, ("qr", "DH-0001")),
        ({"type": "ticket", "code": "BH-0001"}, ("ticket", "BH-0001")),
        ({"type": "approval", "code": "AP-0001"}, ("approval", "AP-0001")),
        ({"type": "products", "items": []}, None),
        ({"type": "quote", "total": 100_000}, None),
    ],
)
def test_artifact_dedup_key_matrix(
    artifact: dict[str, Any], expected_key: tuple[str, str] | None
):
    assert _artifact_dedup_key(artifact) == expected_key


async def test_stream_chat_error_event_hides_internal_exception_details(
    monkeypatch: pytest.MonkeyPatch,
):
    class _BrokenGraph:
        async def astream(self, *args: Any, **kwargs: Any):
            raise RuntimeError("sqlalchemy postgresql://secret:pass@db/sales failed")
            yield {}  # pragma: no cover

    monkeypatch.setattr(chat_api_module, "get_graph", lambda: _BrokenGraph())
    resp = await stream_chat(ChatRequest(session_id="sess-err-safe", message="xin chào"))
    events = [ev async for ev in resp.body_iterator]
    error_events = [ev for ev in events if ev["event"] == "error"]
    assert len(error_events) == 1
    assert "postgresql://" not in error_events[0]["data"]
    assert "sqlalchemy" not in error_events[0]["data"].lower()
    assert "Thử lại" in error_events[0]["data"]
