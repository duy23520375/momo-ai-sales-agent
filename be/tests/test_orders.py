from dataclasses import dataclass
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from sqlalchemy.dialects import postgresql

from app.agent.graph import build_graph
from app.agent.tools import orders as orders_tool_module
from app.agent.tools.orders import create_order_with_qr
from app.api.chat import _summarize_tool_output
from app.guardrails.checks import ToolRecord, run_guardrails
from app.models import Order
from app.services.customer_core import DEFAULT_CUSTOMER_NAME, normalize_vn_phone
from app.services.order_core import (
    aggregate_order_items,
    create_order_in_session,
    format_order_code,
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


async def test_create_order_success_locks_rows_deducts_stock_and_returns_qr_artifact():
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
    assert result["installment"] == {"months": 6, "monthly": 1_409_167}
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


async def test_graph_allows_confirmed_quote_once_and_blocks_cross_turn_duplicate():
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
            "artifact": {
                "type": "qr",
                "order_code": f"DH-000{call_count + 1}",
                "amount": 1_890_000,
                "url": "https://img.vietqr.io/image/demo.png",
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
                return AIMessage(content="Dạ em đã tạo đơn DH-0002 với tổng tiền 1.890.000đ ạ.")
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
