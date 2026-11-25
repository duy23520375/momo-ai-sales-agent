import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.agent.tools.aftersale import upsert_support_ticket, verify_and_lookup_order
from app.api.chat import _summarize_tool_output
from app.guardrails.checks import ToolRecord, run_guardrails
from app.models import Order, Product, Ticket
from app.services.aftersale_core import (
    OrderLookupInput,
    TicketUpsertInput,
    add_months,
    compute_warranty_status,
    format_ticket_code,
    merge_priority,
    normalize_order_code,
    normalize_priority,
    normalize_ticket_code,
    prepare_order_lookup,
    prepare_ticket_upsert,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("dh-0001", "DH-0001"),
        (" DH-0001 ", "DH-0001"),
        ("DH-12345", "DH-12345"),
        (None, None),
        ("", None),
        ("DH-12", None),
        ("ORDER-1", None),
    ],
)
def test_normalize_order_code(raw: str | None, expected: str | None):
    assert normalize_order_code(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("bh-0001", "BH-0001"),
        (" BH-0012 ", "BH-0012"),
        (None, None),
        ("", None),
        ("AP-0001", None),
        ("BH-12", None),
    ],
)
def test_normalize_ticket_code(raw: str | None, expected: str | None):
    assert normalize_ticket_code(raw) == expected


def test_normalize_and_merge_priority():
    assert normalize_priority(None) == "normal"
    assert normalize_priority("") == "normal"
    for raw in ("low", "thấp"):
        assert normalize_priority(raw) == "low"
    for raw in ("normal", "bình thường"):
        assert normalize_priority(raw) == "normal"
    for raw in ("high", "cao"):
        assert normalize_priority(raw) == "high"
    for raw in ("urgent", "khẩn cấp"):
        assert normalize_priority(raw) == "urgent"

    with pytest.raises(ValueError):
        normalize_priority("super")

    assert merge_priority("normal", "high") == "high"
    assert merge_priority("urgent", "low") == "urgent"


def test_format_ticket_code():
    assert format_ticket_code(1) == "BH-0001"
    assert format_ticket_code(42) == "BH-0042"


def test_add_months_and_compute_warranty_status():
    jan31 = datetime(2026, 1, 31, tzinfo=UTC)
    assert add_months(jan31, 1) == datetime(2026, 2, 28, tzinfo=UTC)

    now = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)

    fresh = compute_warranty_status(now - timedelta(days=3), 12, now=now)
    assert fresh["in_warranty"] is True
    assert fresh["exchange_1to1_eligible"] is True
    assert fresh["warranty_remaining_days"] > 350

    mid = compute_warranty_status(now - timedelta(days=30), 12, now=now)
    assert mid["in_warranty"] is True
    assert mid["exchange_1to1_eligible"] is False

    expired = compute_warranty_status(now - timedelta(days=400), 12, now=now)
    assert expired["in_warranty"] is False
    assert expired["warranty_remaining_days"] == 0
    assert expired["exchange_1to1_eligible"] is False


def test_prepare_order_lookup_and_ticket_upsert():
    lookup, err = prepare_order_lookup("DH-12", "0901000111")
    assert lookup is None and err is not None and err["error"] == "INVALID_ORDER_CODE"

    lookup, err = prepare_order_lookup("DH-0001", "")
    assert lookup is None and err is not None and err["error"] == "MISSING_PHONE"

    lookup, err = prepare_order_lookup("DH-0001", "0123456789")
    assert lookup is None and err is not None and err["error"] == "INVALID_PHONE"

    lookup, err = prepare_order_lookup(" dh-0001 ", "+84 901 000 111")
    assert err is None
    assert lookup == OrderLookupInput(order_code="DH-0001", phone="0901000111")

    t_data, t_err = prepare_ticket_upsert("   ")
    assert t_data is None and t_err is not None and t_err["error"] == "MISSING_SUMMARY"

    t_data, t_err = prepare_ticket_upsert("Lỗi phím", priority="super")
    assert t_data is None and t_err is not None and t_err["error"] == "INVALID_PRIORITY"

    t_data, t_err = prepare_ticket_upsert("Lỗi phím", existing_ticket_code="AP-0001")
    assert t_data is None and t_err is not None and t_err["error"] == "INVALID_TICKET_CODE"

    t_data, t_err = prepare_ticket_upsert("Lỗi phím", order_code="BAD-1")
    assert t_data is None and t_err is not None and t_err["error"] == "INVALID_ORDER_CODE"

    t_data, t_err = prepare_ticket_upsert("Lỗi phím", order_code="DH-0001")
    assert t_data is None and t_err is not None and t_err["error"] == "MISSING_PHONE"

    t_data, t_err = prepare_ticket_upsert("Lỗi phím", existing_ticket_code="BH-0001")
    assert t_data is None and t_err is not None and t_err["error"] == "MISSING_PHONE"

    t_data, t_err = prepare_ticket_upsert(
        "Lỗi phím", order_code="null", existing_ticket_code="none"
    )
    assert t_err is None
    assert t_data == TicketUpsertInput(
        summary="Lỗi phím",
        priority="normal",
        order_code=None,
        existing_ticket_code=None,
        phone=None,
    )

    t_data, t_err = prepare_ticket_upsert(
        "  Phím mất Bluetooth  ",
        priority="cao",
        order_code="dh-0001",
        existing_ticket_code="bh-0001",
        phone="+84 901 000 111",
    )
    assert t_err is None
    assert t_data == TicketUpsertInput(
        summary="Phím mất Bluetooth",
        priority="high",
        order_code="DH-0001",
        existing_ticket_code="BH-0001",
        phone="0901000111",
    )


def test_summarize_tool_output_aftersale():
    assert (
        _summarize_tool_output("verify_and_lookup_order", True, {"order_code": "DH-0001"})
        == "Xác thực đơn DH-0001"
    )
    assert (
        _summarize_tool_output(
            "upsert_support_ticket", True, {"action": "created", "code": "BH-0001"}
        )
        == "Tạo phiếu BH-0001"
    )
    assert (
        _summarize_tool_output(
            "upsert_support_ticket", True, {"action": "updated", "code": "BH-0001"}
        )
        == "Gộp phiếu BH-0001"
    )


class _FakeAllResult:
    def __init__(self, rows: list[object]):
        self._rows = rows

    def all(self) -> list[object]:
        return self._rows


class _FakeScalarResult:
    def __init__(self, rows: list[object]):
        self._rows = rows

    def first(self) -> object | None:
        return self._rows[0] if self._rows else None


class _FakeResult:
    def __init__(self, rows: list[object]):
        self._rows = rows

    def first(self) -> object | None:
        return self._rows[0] if self._rows else None

    def all(self) -> list[object]:
        return self._rows

    def scalars(self) -> _FakeScalarResult:
        return _FakeScalarResult(self._rows)


class _FakeBeginCtx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeAftersaleSession:
    def __init__(
        self,
        order_pair: tuple[object, object] | None = None,
        product_warranties: list[tuple[str, int]] | None = None,
        tickets: list[Ticket] | None = None,
        next_ticket_id: int = 1,
        exc: Exception | None = None,
    ):
        self.order_pair = order_pair
        self.product_warranties = product_warranties or []
        self.tickets = tickets if tickets is not None else []
        self.next_ticket_id = next_ticket_id
        self.exc = exc
        self.added: list[object] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def begin(self) -> _FakeBeginCtx:
        return _FakeBeginCtx()

    def add(self, obj: object) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        for obj in self.added:
            if isinstance(obj, Ticket) and obj.id is None:
                obj.id = self.next_ticket_id
                self.next_ticket_id += 1
                self.tickets.append(obj)

    async def execute(self, stmt):
        if self.exc is not None:
            raise self.exc
        col_desc = getattr(stmt, "column_descriptions", None) or []
        first_entity = col_desc[0].get("entity") if col_desc else None
        if first_entity is Order:
            return _FakeResult([self.order_pair] if self.order_pair is not None else [])
        if first_entity is Product or (col_desc and col_desc[0].get("name") == "sku"):
            return _FakeAllResult(self.product_warranties)
        if first_entity is Ticket:
            open_tickets = [t for t in self.tickets if t.status in ("open", "in_progress")]
            return _FakeResult(open_tickets)
        return _FakeResult([])


def _sample_order_and_customer() -> tuple[SimpleNamespace, SimpleNamespace]:
    order = SimpleNamespace(
        id=1,
        order_code="DH-0001",
        customer_id=1,
        items=[
            {
                "sku": "KB-001",
                "name": "Bàn phím cơ không dây KeyFlow K2 Pro (Mac/Win)",
                "qty": 1,
                "unit_price": 1_890_000,
                "line_total": 1_890_000,
            }
        ],
        subtotal=1_890_000,
        discount=0,
        total=1_890_000,
        payment_method="vietqr",
        installment_months=None,
        payment_status="paid",
        order_status="delivered",
        shipping_address="123 Nguyễn Văn Linh, Quận 7, TP.HCM",
        created_at=datetime.now(UTC) - timedelta(days=3),
    )
    customer = SimpleNamespace(
        id=1,
        name="Nguyễn Minh Anh",
        phone="0901000111",
    )
    return order, customer


async def test_verify_and_lookup_order_invalid_phone_skips_db(monkeypatch: pytest.MonkeyPatch):
    called = False

    def _boom():
        nonlocal called
        called = True
        return _FakeAftersaleSession()

    monkeypatch.setattr("app.agent.tools.aftersale.SessionLocal", _boom)
    res = await verify_and_lookup_order.ainvoke({"order_code": "DH-0001", "phone": "123"})
    assert res["ok"] is False
    assert res["error"] == "INVALID_PHONE"
    assert called is False


async def test_verify_and_lookup_order_wrong_phone_blocks_pii(monkeypatch: pytest.MonkeyPatch):
    order, customer = _sample_order_and_customer()
    session = _FakeAftersaleSession(order_pair=(order, customer))
    monkeypatch.setattr("app.agent.tools.aftersale.SessionLocal", lambda: session)

    res = await verify_and_lookup_order.ainvoke({"order_code": "DH-0001", "phone": "0909999999"})
    assert res["ok"] is False
    assert res["error"] == "VERIFICATION_FAILED"
    dumped = json.dumps(res, ensure_ascii=False)
    assert "Nguyễn Minh Anh" not in dumped
    assert "Nguyễn Văn Linh" not in dumped
    assert "KB-001" not in dumped


async def test_verify_and_lookup_order_missing_order(monkeypatch: pytest.MonkeyPatch):
    session = _FakeAftersaleSession(order_pair=None)
    monkeypatch.setattr("app.agent.tools.aftersale.SessionLocal", lambda: session)

    res = await verify_and_lookup_order.ainvoke({"order_code": "DH-9999", "phone": "0901000111"})
    assert res["ok"] is False
    assert res["error"] == "VERIFICATION_FAILED"


async def test_verify_and_lookup_order_success_and_guardrail(monkeypatch: pytest.MonkeyPatch):
    order, customer = _sample_order_and_customer()
    session = _FakeAftersaleSession(
        order_pair=(order, customer),
        product_warranties=[("KB-001", 12)],
    )
    monkeypatch.setattr("app.agent.tools.aftersale.SessionLocal", lambda: session)

    res = await verify_and_lookup_order.ainvoke(
        {"order_code": "dh-0001", "phone": "+84 901 000 111"}
    )
    assert res["ok"] is True
    assert res["verified"] is True
    assert res["order_code"] == "DH-0001"
    assert "shipping_address" not in res["order"]
    assert len(res["items_warranty"]) == 1
    assert res["items_warranty"][0]["sku"] == "KB-001"
    assert res["items_warranty"][0]["in_warranty"] is True
    assert res["items_warranty"][0]["exchange_1to1_eligible"] is True

    violations = run_guardrails(
        "Đơn DH-0001 gồm KB-001 tổng 1.890.000đ đang còn bảo hành ạ.",
        [ToolRecord(name="verify_and_lookup_order", ok=True, output=res)],
    )
    assert violations == []


async def test_verify_and_lookup_order_db_error(monkeypatch: pytest.MonkeyPatch):
    session = _FakeAftersaleSession(exc=RuntimeError("db down"))
    monkeypatch.setattr("app.agent.tools.aftersale.SessionLocal", lambda: session)

    res = await verify_and_lookup_order.ainvoke({"order_code": "DH-0001", "phone": "0901000111"})
    assert res["ok"] is False
    assert res["error"] == "DB_ERROR"


async def test_upsert_support_ticket_blank_summary_skips_db(monkeypatch: pytest.MonkeyPatch):
    called = False

    def _boom():
        nonlocal called
        called = True
        return _FakeAftersaleSession()

    monkeypatch.setattr("app.agent.tools.aftersale.SessionLocal", _boom)
    res = await upsert_support_ticket.ainvoke({"summary": "   ", "priority": "normal"})
    assert res["ok"] is False
    assert res["error"] == "MISSING_SUMMARY"
    assert called is False


async def test_upsert_support_ticket_create_and_merge(monkeypatch: pytest.MonkeyPatch):
    session = _FakeAftersaleSession(order_pair=_sample_order_and_customer(), next_ticket_id=1)
    monkeypatch.setattr("app.agent.tools.aftersale.SessionLocal", lambda: session)

    first = await upsert_support_ticket.ainvoke(
        {
            "summary": "Bàn phím KB-001 mất kết nối Bluetooth sau khi reset",
            "priority": "normal",
            "order_code": "DH-0001",
            "phone": "0901000111",
        }
    )
    assert first["ok"] is True
    assert first["action"] == "created"
    assert first["code"] == "BH-0001"
    assert first["ticket"]["comment_count"] == 1
    assert len(session.tickets) == 1

    violations = run_guardrails(
        "Dạ em đã tạo phiếu bảo hành BH-0001 cho anh/chị rồi ạ.",
        [ToolRecord(name="upsert_support_ticket", ok=True, output=first)],
    )
    assert violations == []

    second = await upsert_support_ticket.ainvoke(
        {
            "summary": "Khách gửi thêm ảnh đèn LED nháy đỏ liên tục",
            "priority": "high",
            "order_code": "DH-0001",
            "phone": "+84 901 000 111",
        }
    )
    assert second["ok"] is True
    assert second["action"] == "updated"
    assert second["code"] == "BH-0001"
    assert second["ticket"]["priority"] == "high"
    assert second["ticket"]["comment_count"] == 2
    assert len(session.tickets) == 1


async def test_upsert_support_ticket_blocks_unverified_and_missing_order(
    monkeypatch: pytest.MonkeyPatch,
):
    order, customer = _sample_order_and_customer()
    existing_ticket = Ticket(
        id=1,
        code="BH-0001",
        kind="warranty",
        order_code="DH-0001",
        status="open",
        priority="normal",
        summary="Bí mật bảo hành KB-001",
        payload={"customer_phone": "0901000111"},
        comments=[{"text": "Bí mật lịch sử lỗi", "created_at": "2026-11-24T00:00:00+00:00"}],
    )
    session = _FakeAftersaleSession(order_pair=(order, customer), tickets=[existing_ticket])
    monkeypatch.setattr("app.agent.tools.aftersale.SessionLocal", lambda: session)

    no_phone = await upsert_support_ticket.ainvoke(
        {"summary": "Thử gộp không SĐT", "order_code": "DH-0001"}
    )
    assert no_phone["ok"] is False
    assert no_phone["error"] == "MISSING_PHONE"

    wrong_phone = await upsert_support_ticket.ainvoke(
        {
            "summary": "Thử đọc trộm phiếu",
            "existing_ticket_code": "BH-0001",
            "phone": "0909999999",
        }
    )
    assert wrong_phone["ok"] is False
    assert wrong_phone["error"] == "VERIFICATION_FAILED"
    dumped = json.dumps(wrong_phone, ensure_ascii=False)
    assert "Bí mật" not in dumped
    assert len(existing_ticket.comments) == 1

    missing_order_session = _FakeAftersaleSession(order_pair=None)
    monkeypatch.setattr("app.agent.tools.aftersale.SessionLocal", lambda: missing_order_session)
    missing_order = await upsert_support_ticket.ainvoke(
        {"summary": "Tạo phiếu đơn ảo", "order_code": "DH-9999", "phone": "0901000111"}
    )
    assert missing_order["ok"] is False
    assert missing_order["error"] == "VERIFICATION_FAILED"
    assert missing_order_session.tickets == []


async def test_upsert_support_ticket_db_error(monkeypatch: pytest.MonkeyPatch):
    session = _FakeAftersaleSession(exc=RuntimeError("db down"))
    monkeypatch.setattr("app.agent.tools.aftersale.SessionLocal", lambda: session)

    res = await upsert_support_ticket.ainvoke(
        {
            "summary": "Lỗi không lên nguồn",
            "priority": "high",
            "order_code": "DH-0001",
            "phone": "0901000111",
        }
    )
    assert res["ok"] is False
    assert res["error"] == "DB_ERROR"
