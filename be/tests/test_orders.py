from dataclasses import dataclass
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool

from app.agent.graph import build_graph
from app.agent.tools import orders as orders_tool_module
from app.agent.tools.orders import create_order_with_qr
from app.api.chat import _summarize_tool_output
from app.guardrails.checks import ToolRecord, run_guardrails
from app.models import Customer, Order
from app.services.customer_core import normalize_vn_phone
from app.services.order_core import (
    aggregate_order_items,
    create_order_in_session,
    next_order_code,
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


class _FakeTransaction:
    def __init__(self, session: "FakeAsyncSession") -> None:
        self._session = session
        self._stock_snapshot: dict[str, int] = {}
        self._orders_len = 0
        self._customers_len = 0

    async def __aenter__(self) -> "_FakeTransaction":
        self._stock_snapshot = {sku: p.stock for sku, p in self._session.products.items()}
        self._orders_len = len(self._session.orders)
        self._customers_len = len(self._session.customers)
        self._session.in_tx = True
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self._session.in_tx = False
        if exc_type is not None:
            for sku, stock in self._stock_snapshot.items():
                self._session.products[sku].stock = stock
            del self._session.orders[self._orders_len :]
            del self._session.customers[self._customers_len :]
            self._session.rolled_back = True
        else:
            self._session.committed = True
        return False


class FakeAsyncSession:
    """In-memory async SQLAlchemy session double for deterministic offline testing."""

    def __init__(
        self,
        products: list[FakeProduct],
        customers: list[FakeCustomer] | None = None,
        edges: list[FakeEdge] | None = None,
        existing_order_codes: list[str] | None = None,
    ) -> None:
        self.products = {p.sku: p for p in products}
        self.customers: list[Any] = list(customers or [])
        self._next_customer_id = max((c.id for c in self.customers), default=0) + 1
        self.edges = edges or []
        self.existing_order_codes = list(existing_order_codes or ["DH-0001"])
        self.orders: list[Order] = []
        self.executed_stmts: list[Any] = []
        self.in_tx = False
        self.committed = False
        self.rolled_back = False
        self.bind = None

    def begin(self) -> _FakeTransaction:
        return _FakeTransaction(self)

    def add(self, obj: Any) -> None:
        if isinstance(obj, Order):
            self.orders.append(obj)
        elif isinstance(obj, Customer):
            if obj.id is None:
                obj.id = self._next_customer_id
                self._next_customer_id += 1
            self.customers.append(obj)

    async def flush(self) -> None:
        return None

    async def __aenter__(self) -> "FakeAsyncSession":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False

    async def execute(self, stmt: Any, params_extra: Any = None) -> _FakeResult:
        self.executed_stmts.append(stmt)
        compiled = stmt.compile()
        params = compiled.params
        sql = str(compiled)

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

        if "FROM customers" in sql:
            phone_vals = [v for k, v in params.items() if k.startswith("phone_")]
            matched = [c for c in self.customers if c.phone in phone_vals]
            return _FakeResult(matched)

        if "FROM orders" in sql:
            all_codes = self.existing_order_codes + [o.order_code for o in self.orders]
            return _FakeResult(all_codes)

        if "FROM kb_edges" in sql:
            src_ids: set[str] = set()
            for key, val in params.items():
                if key.startswith("src_id_") and isinstance(val, (list, tuple, set)):
                    src_ids.update(val)
            matched_edges = [
                e
                for e in self.edges
                if e.src_type == "product" and e.dst_type == "product" and e.src_id in src_ids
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
        customers=[FakeCustomer(id=7, name="Nguyễn Văn An", phone="0901000111")],
        edges=[
            FakeEdge("product", "KB-001", "ACCESSORY_OF", "product", "WR-001"),
            FakeEdge("product", "CHG-002", "RELATED", "product", "CHG-001"),
        ],
        existing_order_codes=["DH-0001"],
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
    assert next_order_code(["DH-0001", "DH-0005", "DH-0002"]) == "DH-0006"
    assert next_order_code([]) == "DH-0001"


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
    assert result["subtotal"] == 3_780_000
    assert result["discount"] == 0
    assert result["total"] == 3_780_000
    assert result["amount"] == 3_780_000
    assert session.products["KB-001"].stock == 8
    assert len(session.orders) == 1
    saved_order = session.orders[0]
    assert saved_order.order_code == "DH-0002"
    assert saved_order.customer_id == 7
    assert saved_order.total == 3_780_000
    assert saved_order.payment_status == "pending"
    assert saved_order.order_status == "created"
    product_selects = [s for s in session.executed_stmts if "FROM products" in str(s.compile())]
    assert any(getattr(s, "_for_update_arg", None) is not None for s in product_selects)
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


async def test_create_order_b2b_discount_installment_and_persists_walkin_customer():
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
    assert session.orders[0].customer_id == 8
    assert any(c.phone == "0909888777" and c.name == "Công ty ABC" for c in session.customers)
    assert session.orders[0].installment_months == 6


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


async def test_out_of_stock_rolls_back_and_related_passes_guardrails():
    session = _build_fake_session()

    result = await create_order_in_session(
        session,
        name="Nguyễn Văn An",
        phone="0901000111",
        address="123 Nguyễn Văn Linh, Q7, TP.HCM",
        items=[{"sku": "KB-001", "qty": 1}, {"sku": "CHG-002", "qty": 1}],
        payment_method="vietqr",
        installment_months=None,
        confirmed_by_user=True,
    )

    assert result["ok"] is False
    assert result["error"] == "OUT_OF_STOCK"
    assert session.rolled_back is True
    assert session.committed is False
    assert session.products["KB-001"].stock == 10
    assert session.products["CHG-002"].stock == 0
    assert session.orders == []
    assert any(r["sku"] == "CHG-001" for r in result.get("related", []))
    violations = run_guardrails(
        "Dạ mẫu này hiện hết hàng, anh/chị tham khảo mẫu CHG-001 giá 690.000đ đang còn hàng ạ.",
        [ToolRecord(name="create_order_with_qr", ok=False, output=result)],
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


async def test_graph_tools_node_prevents_duplicate_order_in_same_turn():
    call_count = 0

    @tool
    async def stub_create_order_with_qr() -> dict[str, Any]:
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

    class _DoubleCallLLM:
        def __init__(self) -> None:
            self.step = 0

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.step += 1
            if self.step == 1:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "create_order_with_qr", "args": {}, "id": "call-1"},
                        {"name": "create_order_with_qr", "args": {}, "id": "call-2"},
                    ],
                )
            return AIMessage(content="Dạ em đã tạo đơn DH-0002 với tổng tiền 1.890.000đ ạ.")

    graph = build_graph(
        llm=_DoubleCallLLM(),
        tools_by_name={"create_order_with_qr": stub_create_order_with_qr},
    )
    result = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="xác nhận đặt đơn")],
            "turn_id": "turn-dup-1",
            "guard_retries": 0,
        },
        config={"configurable": {"thread_id": "thread-dup-1"}, "recursion_limit": 25},
    )

    assert call_count == 1
    assert result["guard_result"]["passed"] is True
    records = result["tool_records"]
    assert len(records) == 2
    assert records[0]["output"]["order_code"] == "DH-0002"
    assert records[1]["output"]["order_code"] == "DH-0002"
    assert records[1]["output"].get("already_created") is True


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
