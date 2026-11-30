from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr

from app.agent.tools.approvals import request_owner_approval
from app.api.chat import _summarize_tool_output
from app.config import settings
from app.guardrails.checks import ToolRecord, run_guardrails
from app.main import app
from app.models import Order, Product, Ticket
from app.services.approval_core import (
    ApprovalRequestInput,
    compute_discounted_order_totals,
    compute_order_updates_for_decision,
    format_approval_code,
    normalize_approval_code,
    normalize_approval_kind,
    prepare_approval_request,
)
from app.services.owner_auth import issue_owner_token


@pytest.fixture(autouse=True)
def approval_owner_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "owner_password", SecretStr("test-owner-password"))


def _approval_client(transport: httpx.ASGITransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": f"Bearer {issue_owner_token()}"},
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("b2b_discount", "b2b_discount"),
        ("bulk_discount", "b2b_discount"),
        ("wholesale_discount", "b2b_discount"),
        ("wholesale", "b2b_discount"),
        ("giảm giá sỉ", "b2b_discount"),
        ("discount", "b2b_discount"),
        ("receipt_review", "receipt_review"),
        ("bill nghi vấn", "receipt_review"),
        ("refund_exception", "refund_exception"),
        ("đổi trả", "refund_exception"),
        ("hoàn tiền", "refund_exception"),
    ],
)
def test_normalize_approval_kind_valid(raw: str, expected: str):
    assert normalize_approval_kind(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "   ", "unknown_kind"])
def test_normalize_approval_kind_invalid(raw: str | None):
    with pytest.raises(ValueError):
        normalize_approval_kind(raw)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("ap-0001", "AP-0001"),
        (" AP-0012 ", "AP-0012"),
        ("AP-12345", "AP-12345"),
        (None, None),
        ("", None),
        ("BH-0001", None),
        ("AP-12", None),
    ],
)
def test_normalize_approval_code(raw: str | None, expected: str | None):
    assert normalize_approval_code(raw) == expected


def test_format_approval_code():
    assert format_approval_code(1) == "AP-0001"
    assert format_approval_code(42) == "AP-0042"


def test_compute_order_updates_for_decision():
    assert compute_order_updates_for_decision("receipt_review", "approved") == {
        "payment_status": "paid",
        "order_status": "confirmed",
    }
    assert compute_order_updates_for_decision("receipt_review", "rejected") == {
        "payment_status": "pending",
    }
    assert compute_order_updates_for_decision("refund_exception", "approved") == {
        "order_status": "refund_approved",
    }
    assert compute_order_updates_for_decision("refund_exception", "rejected") == {}
    assert compute_order_updates_for_decision("b2b_discount", "approved") == {}
    assert compute_order_updates_for_decision("b2b_discount", "rejected") == {}


def test_compute_discounted_order_totals():
    assert compute_discounted_order_totals(2_280_000, 12) == (273_600, 2_006_400)
    # 1_890_005 * 15 / 100 = 283500.75 -> ROUND_HALF_UP = 283501
    assert compute_discounted_order_totals(1_890_005, 15) == (283_501, 1_606_504)


def test_prepare_approval_request():
    data, err = prepare_approval_request("unknown", "Cần duyệt")
    assert data is None and err is not None and err["error"] == "INVALID_APPROVAL_KIND"

    data, err = prepare_approval_request("b2b_discount", "   ", requested_discount_pct=15)
    assert data is None and err is not None and err["error"] == "MISSING_SUMMARY"

    data, err = prepare_approval_request(
        "b2b_discount", "Giảm 15%", order_code="BAD-1", requested_discount_pct=15
    )
    assert data is None and err is not None and err["error"] == "INVALID_ORDER_CODE"

    data, err = prepare_approval_request("b2b_discount", "Xin giảm sỉ", requested_discount_pct=None)
    assert data is None and err is not None and err["error"] == "MISSING_DISCOUNT_PCT"

    for bad_pct in (0, -5, 10, 51, 100, "15%", True, False, 12.5):
        data, err = prepare_approval_request(
            "b2b_discount", "Giảm sâu", requested_discount_pct=bad_pct
        )
        assert data is None and err is not None and err["error"] == "INVALID_DISCOUNT_PCT"

    for kind in ("receipt_review", "refund_exception"):
        for missing_order in (None, "", "null"):
            data, err = prepare_approval_request(kind, "Cần kiểm tra", order_code=missing_order)
            assert data is None and err is not None and err["error"] == "MISSING_ORDER_CODE"

    for edge_pct in (11, 50):
        ok_b2b, err = prepare_approval_request(
            "b2b_discount", f"Xin giảm {edge_pct}%", requested_discount_pct=edge_pct
        )
        assert err is None and ok_b2b is not None and ok_b2b.requested_discount_pct == edge_pct

    b2b, err = prepare_approval_request(
        "b2b_discount",
        "  Khách công ty mua 15 bộ xin giảm 15%  ",
        order_code="dh-0002",
        requested_discount_pct=15,
    )
    assert err is None
    assert b2b == ApprovalRequestInput(
        approval_kind="b2b_discount",
        summary="Khách công ty mua 15 bộ xin giảm 15%",
        order_code="DH-0002",
        requested_discount_pct=15,
        priority="normal",
    )

    receipt, err = prepare_approval_request(
        "receipt_review", "Bill nghi trùng mã giao dịch", order_code="DH-0003"
    )
    assert err is None and receipt is not None and receipt.priority == "high"

    for null_order in ("null", "None", " n/a "):
        no_order, err = prepare_approval_request(
            "bulk_discount",
            "Đặt 20 ghế xin giảm 15%",
            order_code=null_order,
            requested_discount_pct=15,
        )
        assert err is None and no_order is not None
        assert no_order.approval_kind == "b2b_discount"
        assert no_order.order_code is None


def test_summarize_tool_output_approvals():
    assert (
        _summarize_tool_output(
            "request_owner_approval", True, {"action": "created", "code": "AP-0001"}
        )
        == "Chờ duyệt AP-0001"
    )
    assert (
        _summarize_tool_output(
            "request_owner_approval", True, {"action": "updated", "code": "AP-0001"}
        )
        == "Cập nhật duyệt AP-0001"
    )


class _FakeScalarResult:
    def __init__(self, rows: list[object]):
        self._rows = rows

    def first(self) -> object | None:
        return self._rows[0] if self._rows else None

    def all(self) -> list[object]:
        return self._rows


class _FakeResult:
    def __init__(self, rows: list[object], scalar: int | None = None):
        self._rows = rows
        self._scalar = scalar

    def scalars(self) -> _FakeScalarResult:
        return _FakeScalarResult(self._rows)

    def scalar_one(self) -> int:
        return 0 if self._scalar is None else self._scalar


class _FakeBeginCtx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


def _match_ticket_clause(ticket: Ticket, crit: object) -> bool:
    if hasattr(crit, "clauses"):
        return any(_match_ticket_clause(ticket, sub) for sub in crit.clauses)

    left = getattr(crit, "left", None)
    right = getattr(crit, "right", None)
    right_val = getattr(right, "value", None)
    left_name = getattr(left, "name", None)
    if left_name == "id" and right_val is not None:
        op_name = getattr(getattr(crit, "operator", None), "__name__", "")
        if op_name == "ne":
            return ticket.id != right_val
        return ticket.id == right_val
    if left_name == "code" and isinstance(right_val, (list, tuple, set)):
        return ticket.code in right_val
    if left_name == "code" and right_val is not None:
        return ticket.code == right_val
    if left_name == "status" and isinstance(right_val, str):
        return ticket.status == right_val
    if left_name == "status" and isinstance(right_val, (list, tuple, set)):
        return ticket.status in right_val
    if left_name == "order_code" and isinstance(right_val, (list, tuple, set)):
        return ticket.order_code in right_val
    if left_name == "order_code" and right.__class__.__name__ == "Null":
        return ticket.order_code is None
    if left_name == "order_code" and right_val is not None:
        return ticket.order_code == right_val
    if getattr(getattr(left, "left", None), "name", None) == "payload":
        key = getattr(getattr(left, "right", None), "value", None)
        actual = (ticket.payload or {}).get(key if isinstance(key, str) else "approval_kind")
        if right.__class__.__name__ == "Null":
            return actual is None
        return actual == right_val
    return True


class _FakeApprovalSession:
    def __init__(
        self,
        tickets: list[Ticket] | None = None,
        orders: list[SimpleNamespace] | None = None,
        products: list[SimpleNamespace] | None = None,
        next_ticket_id: int = 1,
        exc: Exception | None = None,
    ):
        self.tickets = tickets if tickets is not None else []
        self.orders = orders if orders is not None else []
        self.products = products if products is not None else []
        self.next_ticket_id = next_ticket_id
        self.exc = exc
        self.added: list[object] = []
        self.executed_stmts: list[object] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def begin(self) -> _FakeBeginCtx:
        return _FakeBeginCtx()

    def begin_nested(self) -> _FakeBeginCtx:
        return _FakeBeginCtx()

    async def refresh(self, obj: object) -> None:
        return None

    def add(self, obj: object) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        if self.exc is not None:
            raise self.exc
        for obj in self.added:
            if isinstance(obj, Ticket) and obj.id is None:
                obj.id = self.next_ticket_id
                self.next_ticket_id += 1
                if obj.created_at is None:
                    obj.created_at = datetime.now(UTC)
                self.tickets.append(obj)

    async def execute(self, stmt):
        if self.exc is not None:
            raise self.exc
        self.executed_stmts.append(stmt)
        col_desc = getattr(stmt, "column_descriptions", None) or []
        first_col = col_desc[0] if col_desc else {}
        entity = first_col.get("entity")
        if entity is Ticket and first_col.get("name") == "count":
            rows = [t for t in self.tickets if t.kind == "approval"]
            for crit in getattr(stmt, "_where_criteria", ()):
                rows = [t for t in rows if _match_ticket_clause(t, crit)]
            return _FakeResult([], scalar=len(rows))
        if entity is Ticket:
            rows = [t for t in self.tickets if t.kind == "approval"]
            for crit in getattr(stmt, "_where_criteria", ()):
                rows = [t for t in rows if _match_ticket_clause(t, crit)]
            ordered = list(reversed(rows))
            limit_val = getattr(getattr(stmt, "_limit_clause", None), "value", None)
            if isinstance(limit_val, int):
                ordered = ordered[:limit_val]
            if first_col.get("name") == "id":
                return _FakeResult([t.id for t in ordered])
            return _FakeResult(ordered)
        if entity is Order:
            rows = list(self.orders)
            for crit in getattr(stmt, "_where_criteria", ()):
                left_name = getattr(getattr(crit, "left", None), "name", None)
                right_val = getattr(getattr(crit, "right", None), "value", None)
                if left_name == "order_code" and isinstance(right_val, (list, tuple, set)):
                    rows = [o for o in rows if o.order_code in right_val]
                elif left_name == "order_code" and right_val is not None:
                    rows = [o for o in rows if o.order_code == right_val]
            if first_col.get("name") == "id":
                return _FakeResult([getattr(o, "id", idx + 1) for idx, o in enumerate(rows)])
            return _FakeResult(rows)
        if entity is Product:
            rows = list(self.products)
            for crit in getattr(stmt, "_where_criteria", ()):
                left_name = getattr(getattr(crit, "left", None), "name", None)
                right_val = getattr(getattr(crit, "right", None), "value", None)
                if left_name == "sku" and isinstance(right_val, (list, tuple, set)):
                    rows = [p for p in rows if p.sku in right_val]
            rows.sort(key=lambda p: p.sku)
            return _FakeResult(rows)
        return _FakeResult([])


async def test_request_owner_approval_invalid_kind_skips_db(monkeypatch: pytest.MonkeyPatch):
    called = False

    def _boom():
        nonlocal called
        called = True
        return _FakeApprovalSession()

    monkeypatch.setattr("app.agent.tools.approvals.SessionLocal", _boom)
    res = await request_owner_approval.ainvoke({"kind": "invalid", "summary": "Xin giảm giá"})
    assert res["ok"] is False
    assert res["error"] == "INVALID_APPROVAL_KIND"
    assert called is False


async def test_request_owner_approval_create_dedup_and_guardrail(
    monkeypatch: pytest.MonkeyPatch,
):
    order = SimpleNamespace(
        id=1, order_code="DH-0002", payment_status="pending", order_status="created"
    )
    session = _FakeApprovalSession(orders=[order], next_ticket_id=1)
    monkeypatch.setattr("app.agent.tools.approvals.SessionLocal", lambda: session)

    first = await request_owner_approval.ainvoke(
        {
            "kind": "b2b_discount",
            "summary": "Công ty NovaTech mua 15 bộ xin giảm 15%",
            "order_code": "DH-0002",
            "requested_discount_pct": 15,
        }
    )
    assert first["ok"] is True
    assert first["action"] == "created"
    assert first["code"] == "AP-0001"
    assert first["approval"]["approval_kind"] == "b2b_discount"
    assert first["approval"]["requested_discount_pct"] == 15
    assert len(session.tickets) == 1

    violations = run_guardrails(
        "Em đã gửi yêu cầu duyệt mã AP-0001 cho quản lý rồi ạ.",
        [ToolRecord(name="request_owner_approval", ok=True, output=first)],
    )
    assert violations == []

    second = await request_owner_approval.ainvoke(
        {
            "kind": "b2b_discount",
            "summary": "Khách nhắc cần duyệt gấp trong hôm nay",
            "order_code": "DH-0002",
            "requested_discount_pct": 18,
        }
    )
    assert second["ok"] is True
    assert second["action"] == "updated"
    assert second["code"] == "AP-0001"
    assert second["approval"]["requested_discount_pct"] == 18
    assert len(second["approval"]["comments"]) == 2
    assert len(session.tickets) == 1


async def test_unlinked_discount_approval_is_scoped_to_quoted_basket(monkeypatch):
    session = _FakeApprovalSession(next_ticket_id=1)
    monkeypatch.setattr("app.agent.tools.approvals.SessionLocal", lambda: session)
    result = await request_owner_approval.ainvoke(
        {"kind": "b2b_discount", "summary": "Giảm giá trackpad", "requested_discount_pct": 15},
        config={"configurable": {
            "chat_session_id": "draft-session",
            "discount_draft_items": [{"sku": "MS-005", "qty": 1}],
        }},
    )
    assert result["ok"]
    assert session.tickets[0].order_code is None
    assert session.tickets[0].payload["draft_session_id"] == "draft-session"
    assert session.tickets[0].payload["draft_items"] == {"MS-005": 1}
    assert "MS-005 × 1" in session.tickets[0].summary


async def test_request_owner_approval_rejects_unknown_order(monkeypatch: pytest.MonkeyPatch):
    session = _FakeApprovalSession(orders=[])
    monkeypatch.setattr("app.agent.tools.approvals.SessionLocal", lambda: session)

    res = await request_owner_approval.ainvoke(
        {
            "kind": "receipt_review",
            "summary": "Kiểm tra bill nghi vấn",
            "order_code": "DH-9999",
        }
    )
    assert res["ok"] is False
    assert res["error"] == "ORDER_NOT_FOUND"
    assert session.tickets == []


async def test_request_owner_approval_catches_unexpected_validation_exception(
    monkeypatch: pytest.MonkeyPatch,
):
    def _explode(**kwargs):
        raise RuntimeError("unexpected validation bug")

    monkeypatch.setattr("app.agent.tools.approvals.prepare_approval_request", _explode)
    res = await request_owner_approval.ainvoke(
        {"kind": "b2b_discount", "summary": "Xin giảm 15%", "requested_discount_pct": 15}
    )
    assert res["ok"] is False
    assert res["error"] == "DB_ERROR"


async def test_request_owner_approval_db_error(monkeypatch: pytest.MonkeyPatch):
    session = _FakeApprovalSession(exc=RuntimeError("db down"))
    monkeypatch.setattr("app.agent.tools.approvals.SessionLocal", lambda: session)

    res = await request_owner_approval.ainvoke(
        {
            "kind": "refund_exception",
            "summary": "Khách xin đổi hàng ngày thứ 10",
            "order_code": "DH-0001",
        }
    )
    assert res["ok"] is False
    assert res["error"] == "DB_ERROR"


async def test_request_owner_approval_dedups_seeded_open_ticket_without_kind(
    monkeypatch: pytest.MonkeyPatch,
):
    seeded = Ticket(
        id=2,
        code="AP-0001",
        kind="approval",
        order_code="DH-0002",
        status="open",
        priority="high",
        summary="Công ty NovaTech xin chiết khấu sỉ 12%",
        payload={"requested_discount_pct": 12, "customer_phone": "0902000222"},
        comments=[],
        created_at=datetime.now(UTC),
    )
    order = SimpleNamespace(
        id=2, order_code="DH-0002", payment_status="paid", order_status="delivered"
    )
    session = _FakeApprovalSession(tickets=[seeded], orders=[order], next_ticket_id=3)
    monkeypatch.setattr("app.agent.tools.approvals.SessionLocal", lambda: session)

    # DH-0002 is already paid: a new purchase must not reopen (and inherit 12% from) its ticket.
    refused = await request_owner_approval.ainvoke(
        {
            "kind": "b2b_discount",
            "summary": "NovaTech nhắc duyệt 15% cho đơn DH-0002",
            "order_code": "DH-0002",
            "requested_discount_pct": 15,
        }
    )
    assert refused["ok"] is False
    assert refused["error"] == "ORDER_NOT_DISCOUNTABLE"
    assert seeded.comments == []
    assert seeded.payload["requested_discount_pct"] == 12
    assert len(session.tickets) == 1

    separate = await request_owner_approval.ainvoke(
        {
            "kind": "receipt_review",
            "summary": "Bill đơn DH-0002 cần kiểm tra lại",
            "order_code": "DH-0002",
        }
    )
    assert separate["ok"] is True
    assert separate["action"] == "created"
    assert separate["code"] == "AP-0003"
    assert len(session.tickets) == 2


async def test_request_owner_approval_never_merges_into_another_chat_session(monkeypatch):
    order = SimpleNamespace(
        id=1, order_code="DH-0009", payment_status="pending", order_status="created", total=10
    )
    session = _FakeApprovalSession(orders=[order], next_ticket_id=1)
    monkeypatch.setattr("app.agent.tools.approvals.SessionLocal", lambda: session)

    def _args(summary: str, pct: int) -> dict:
        return {
            "kind": "b2b_discount",
            "summary": summary,
            "order_code": "DH-0009",
            "requested_discount_pct": pct,
        }

    old = await request_owner_approval.ainvoke(
        _args("Phiên cũ xin 12%", 12),
        config={"configurable": {"chat_session_id": "old-chat"}},
    )
    new = await request_owner_approval.ainvoke(
        _args("Phiên mới xin 20%", 20),
        config={"configurable": {"chat_session_id": "new-chat"}},
    )
    again = await request_owner_approval.ainvoke(
        _args("Phiên mới nhắc lại 18%", 18),
        config={"configurable": {"chat_session_id": "new-chat"}},
    )

    assert old["action"] == "created" and new["action"] == "created"
    assert old["code"] != new["code"]
    assert again["action"] == "updated" and again["code"] == new["code"]
    old_ticket, new_ticket = session.tickets
    assert [c["text"] for c in old_ticket.comments] == ["Phiên cũ xin 12%"]
    assert old_ticket.payload["requested_discount_pct"] == 12
    assert new_ticket.payload["chat_session_id"] == "new-chat"
    assert new_ticket.payload["requested_discount_pct"] == 18
    assert again["approval"]["summary"] == "Phiên mới nhắc lại 18%"


async def test_request_owner_approval_dedups_draft_and_isolates_seeded(monkeypatch):
    order = SimpleNamespace(
        id=1, order_code="DH-0009", payment_status="pending", order_status="created", total=10
    )
    seeded = Ticket(
        id=1,
        code="AP-0001",
        kind="approval",
        order_code="DH-0009",
        status="open",
        priority="normal",
        summary="Seeded ticket without chat_session_id",
        payload={"approval_kind": "b2b_discount", "requested_discount_pct": 15},
        comments=[],
    )
    session = _FakeApprovalSession(tickets=[seeded], orders=[order], next_ticket_id=2)
    monkeypatch.setattr("app.agent.tools.approvals.SessionLocal", lambda: session)

    # Real runtime chat_session_id must NEVER merge into seeded AP-0001 (chat_session_id=None).
    real_sid = await request_owner_approval.ainvoke(
        {
            "kind": "b2b_discount",
            "summary": "Phiên thật xin giảm 12%",
            "order_code": "DH-0009",
            "requested_discount_pct": 12,
        },
        config={"configurable": {"chat_session_id": "real-session-1"}},
    )
    assert real_sid["action"] == "created" and real_sid["code"] == "AP-0002"

    # Unlinked draft basket: second call in SAME session + basket updates existing pending ticket.
    cfg_a = {
        "configurable": {
            "chat_session_id": "sess-a",
            "discount_draft_items": [{"sku": "KB-001", "qty": 15}],
        }
    }
    cfg_b = {
        "configurable": {
            "chat_session_id": "sess-b",
            "discount_draft_items": [{"sku": "KB-001", "qty": 15}],
        }
    }
    d1 = await request_owner_approval.ainvoke(
        {"kind": "b2b_discount", "summary": "Xin giảm 15%", "requested_discount_pct": 15},
        config=cfg_a,
    )
    d2 = await request_owner_approval.ainvoke(
        {
            "kind": "b2b_discount",
            "summary": "Bổ sung ghi chú giao sáng thứ Hai",
            "requested_discount_pct": 16,
        },
        config=cfg_a,
    )
    d3 = await request_owner_approval.ainvoke(
        {"kind": "b2b_discount", "summary": "Phiên khác xin 14%", "requested_discount_pct": 14},
        config=cfg_b,
    )
    assert d1["action"] == "created"
    assert d2["action"] == "updated" and d2["code"] == d1["code"]
    assert d2["approval"]["requested_discount_pct"] == 16
    assert d3["action"] == "created" and d3["code"] != d1["code"]


def _make_approval_ticket(
    tid: int,
    code: str,
    approval_kind: str,
    order_code: str | None,
    status: str = "pending",
) -> Ticket:
    return Ticket(
        id=tid,
        code=code,
        kind="approval",
        order_code=order_code,
        status=status,
        priority="high" if approval_kind == "receipt_review" else "normal",
        summary=f"Yêu cầu {approval_kind}",
        payload={"approval_kind": approval_kind, "requested_discount_pct": None},
        comments=[
            {"text": f"Yêu cầu {approval_kind}", "created_at": datetime.now(UTC).isoformat()}
        ],
        created_at=datetime.now(UTC),
    )


async def test_approvals_api_list_approve_reject_and_errors(monkeypatch: pytest.MonkeyPatch):
    t1 = _make_approval_ticket(1, "AP-0001", "receipt_review", "DH-0001", status="pending")
    t2 = _make_approval_ticket(2, "AP-0002", "receipt_review", "DH-0002", status="pending")
    o1 = SimpleNamespace(
        order_code="DH-0001", payment_status="review_required", order_status="created"
    )
    o2 = SimpleNamespace(
        order_code="DH-0002", payment_status="review_required", order_status="created"
    )
    session = _FakeApprovalSession(tickets=[t1, t2], orders=[o1, o2])
    monkeypatch.setattr("app.api.approvals.SessionLocal", lambda: session)

    transport = httpx.ASGITransport(app=app)
    async with _approval_client(transport) as client:
        resp_list = await client.get("/api/approvals")
        assert resp_list.status_code == 200
        body = resp_list.json()
        assert body["total"] == 2
        assert {item["code"] for item in body["items"]} == {"AP-0001", "AP-0002"}

        bad_status = await client.get("/api/approvals?status=unknown")
        assert bad_status.status_code == 400

        bad_kind = await client.get("/api/approvals?approval_kind=unknown")
        assert bad_kind.status_code == 400

        bad_code = await client.post("/api/approvals/BAD-1/approve", json={})
        assert bad_code.status_code == 400

        not_found = await client.post("/api/approvals/AP-9999/approve", json={})
        assert not_found.status_code == 404

        approve_resp = await client.post(
            "/api/approvals/AP-0001/approve",
            json={"reviewer_note": "Đã đối chiếu sao kê VCB"},
        )
        assert approve_resp.status_code == 200
        app_data = approve_resp.json()
        assert app_data["order_updated"] is True
        assert app_data["approval"]["status"] == "approved"
        assert app_data["approval"]["reviewer_note"] == "Đã đối chiếu sao kê VCB"
        assert o1.payment_status == "paid"
        assert o1.order_status == "confirmed"

        conflict_resp = await client.post("/api/approvals/AP-0001/approve", json={})
        assert conflict_resp.status_code == 409

        reject_resp = await client.post(
            "/api/approvals/AP-0002/reject",
            json={"reviewer_note": "Chưa thấy tiền vào tài khoản"},
        )
        assert reject_resp.status_code == 200
        rej_data = reject_resp.json()
        assert rej_data["order_updated"] is True
        assert rej_data["approval"]["status"] == "rejected"
        assert o2.payment_status == "pending"


async def test_approvals_api_handles_seeded_open_ticket(monkeypatch: pytest.MonkeyPatch):
    seeded = Ticket(
        id=2,
        code="AP-0001",
        kind="approval",
        order_code="DH-0002",
        status="open",
        priority="high",
        summary="Công ty NovaTech xin chiết khấu sỉ 12%",
        payload={"requested_discount_pct": 12, "customer_phone": "0902000222"},
        comments=[],
        created_at=datetime.now(UTC),
    )
    other_kind = _make_approval_ticket(
        3, "AP-0002", "receipt_review", "DH-0003", status="pending"
    )
    session = _FakeApprovalSession(tickets=[seeded, other_kind])
    monkeypatch.setattr("app.api.approvals.SessionLocal", lambda: session)

    transport = httpx.ASGITransport(app=app)
    async with _approval_client(transport) as client:
        filtered_b2b = await client.get("/api/approvals?approval_kind=b2b_discount")
        assert filtered_b2b.status_code == 200
        assert filtered_b2b.json()["total"] == 1
        assert filtered_b2b.json()["items"][0]["code"] == "AP-0001"

        pending_resp = await client.get("/api/approvals?status=pending")
        assert pending_resp.status_code == 200
        assert pending_resp.json()["total"] == 2
        assert {i["code"] for i in pending_resp.json()["items"]} == {"AP-0001", "AP-0002"}

        approve_resp = await client.post(
            "/api/approvals/AP-0001/approve",
            json={"reviewer_note": "Đồng ý duyệt 12% cho NovaTech"},
        )
        assert approve_resp.status_code == 200
        data = approve_resp.json()
        assert data["approval"]["status"] == "approved"
        assert data["approval"]["approved_discount_pct"] == 12
        assert data["order_updated"] is False

        repeat_resp = await client.post("/api/approvals/AP-0001/approve", json={})
        assert repeat_resp.status_code == 409


async def test_approvals_api_b2b_updates_pending_order_skips_paid_and_counts_total(
    monkeypatch: pytest.MonkeyPatch,
):
    pending_ticket_1 = Ticket(
        id=10,
        code="AP-0010",
        kind="approval",
        order_code="DH-0005",
        status="pending",
        priority="normal",
        summary="Mua sỉ xin giảm 15%",
        payload={"approval_kind": "b2b_discount", "requested_discount_pct": 15},
        comments=[],
        created_at=datetime.now(UTC),
    )
    pending_ticket_2 = Ticket(
        id=11,
        code="AP-0011",
        kind="approval",
        order_code="DH-0007",
        status="pending",
        priority="normal",
        summary="Mua sỉ xin giảm 18%",
        payload={"approval_kind": "b2b_discount", "requested_discount_pct": 18},
        comments=[],
        created_at=datetime.now(UTC),
    )
    paid_ticket = Ticket(
        id=12,
        code="AP-0012",
        kind="approval",
        order_code="DH-0002",
        status="pending",
        priority="normal",
        summary="Đơn đã trả tiền xin giảm thêm",
        payload={"approval_kind": "b2b_discount", "requested_discount_pct": 15},
        comments=[],
        created_at=datetime.now(UTC),
    )
    o_pending_1 = SimpleNamespace(
        id=5,
        order_code="DH-0005",
        subtotal=2_280_000,
        discount=0,
        total=2_280_000,
        payment_status="pending",
        order_status="created",
    )
    o_pending_2 = SimpleNamespace(
        id=7,
        order_code="DH-0007",
        subtotal=1_780_000,
        discount=0,
        total=1_780_000,
        payment_status="pending",
        order_status="created",
    )
    o_paid = SimpleNamespace(
        id=2,
        order_code="DH-0002",
        subtotal=27_800_000,
        discount=1_390_000,
        total=26_410_000,
        payment_status="paid",
        order_status="delivered",
    )
    session = _FakeApprovalSession(
        tickets=[pending_ticket_1, pending_ticket_2, paid_ticket],
        orders=[o_pending_1, o_pending_2, o_paid],
    )
    monkeypatch.setattr("app.api.approvals.SessionLocal", lambda: session)

    transport = httpx.ASGITransport(app=app)
    async with _approval_client(transport) as client:
        # Pagination total must reflect matching count BEFORE limit=1 truncation.
        paged = await client.get("/api/approvals?limit=1")
        assert paged.status_code == 200
        assert len(paged.json()["items"]) == 1
        assert paged.json()["total"] == 3

        # Approve using owner override percentage (12% instead of 15%).
        app_override = await client.post(
            "/api/approvals/AP-0010/approve",
            json={"approved_discount_pct": 12, "reviewer_note": "Chỉ duyệt 12%"},
        )
        assert app_override.status_code == 200
        body_10 = app_override.json()
        assert body_10["order_updated"] is True
        assert body_10["approval"]["approved_discount_pct"] == 12
        assert o_pending_1.discount == 273_600
        assert o_pending_1.total == 2_006_400

        # Approve falling back to requested_discount_pct (18%).
        app_default = await client.post("/api/approvals/AP-0011/approve", json={})
        assert app_default.status_code == 200
        body_11 = app_default.json()
        assert body_11["order_updated"] is True
        assert body_11["approval"]["approved_discount_pct"] == 18
        assert o_pending_2.discount == 320_400
        assert o_pending_2.total == 1_459_600

        # Paid order must NEVER have its discount/total mutated.
        app_paid = await client.post("/api/approvals/AP-0012/approve", json={})
        assert app_paid.status_code == 200
        assert app_paid.json()["order_updated"] is False
        assert o_paid.discount == 1_390_000
        assert o_paid.total == 26_410_000

        # Invalid approved_discount_pct values are rejected by schema validation (422).
        for bad in (0, 51, True):
            bad_resp = await client.post(
                "/api/approvals/AP-0012/approve",
                json={"approved_discount_pct": bad},
            )
            assert bad_resp.status_code == 422


async def test_approvals_api_refund_exception_restores_stock_once_and_skips_on_reject(
    monkeypatch: pytest.MonkeyPatch,
):
    t_approve = _make_approval_ticket(
        20, "AP-0020", "refund_exception", "DH-0005", status="pending"
    )
    t_receipt = _make_approval_ticket(
        23, "AP-0023", "receipt_review", "DH-0005", status="pending"
    )
    t_dup = _make_approval_ticket(21, "AP-0021", "refund_exception", "DH-0005", status="pending")
    t_reject = _make_approval_ticket(
        22, "AP-0022", "refund_exception", "DH-0006", status="pending"
    )
    o5 = SimpleNamespace(
        id=5,
        order_code="DH-0005",
        payment_status="pending",
        order_status="created",
        items=[{"sku": "KB-001", "qty": 2}, {"sku": "WR-001", "qty": 1}],
    )
    o6 = SimpleNamespace(
        id=6,
        order_code="DH-0006",
        payment_status="paid",
        order_status="delivered",
        items=[{"sku": "KB-001", "qty": 1}],
    )
    p_kb = SimpleNamespace(sku="KB-001", stock=14)
    p_wr = SimpleNamespace(sku="WR-001", stock=28)
    session = _FakeApprovalSession(
        tickets=[t_approve, t_receipt, t_dup, t_reject],
        orders=[o5, o6],
        products=[p_kb, p_wr],
    )
    monkeypatch.setattr("app.api.approvals.SessionLocal", lambda: session)

    transport = httpx.ASGITransport(app=app)
    async with _approval_client(transport) as client:
        # Approving refund_exception restores KB-001 (+2) & WR-001 (+1) with FOR UPDATE.
        ok_resp = await client.post(
            "/api/approvals/AP-0020/approve",
            json={"reviewer_note": "Chấp nhận hủy đơn DH-0005"},
        )
        assert ok_resp.status_code == 200
        assert ok_resp.json()["order_updated"] is True
        assert o5.order_status == "refund_approved"
        assert p_kb.stock == 16
        assert p_wr.stock == 29
        assert any(
            getattr(s, "_for_update_arg", None) is not None
            and any(
                d.get("entity") is Product
                for d in (getattr(s, "column_descriptions", None) or [])
            )
            for s in session.executed_stmts
        )

        # Approving receipt_review AFTER refund_approved must NOT overwrite order_status back!
        rec_resp = await client.post("/api/approvals/AP-0023/approve", json={})
        assert rec_resp.status_code == 200
        assert rec_resp.json()["order_updated"] is False
        assert o5.order_status == "refund_approved"

        # Even if order_status were manually reset, a second refund_exception approval
        # must NEVER double-restock because an approved refund_exception already exists!
        o5.order_status = "confirmed"
        dup_resp = await client.post("/api/approvals/AP-0021/approve", json={})
        assert dup_resp.status_code == 200
        assert p_kb.stock == 16
        assert p_wr.stock == 29

        # Rejecting refund_exception must NEVER restore stock.
        rej_resp = await client.post("/api/approvals/AP-0022/reject", json={})
        assert rej_resp.status_code == 200
        assert o6.order_status == "delivered"
        assert p_kb.stock == 16


@pytest.mark.asyncio
async def test_b2b_discount_approval_does_not_mutate_refunded_or_cancelled_unpaid_order(
    monkeypatch: pytest.MonkeyPatch,
):
    """Review #3 regression: approving an old b2b_discount ticket on an unpaid order whose
    order_status is already 'refund_approved' or 'cancelled' must NOT alter discount/total.
    """
    t_b2b = _make_approval_ticket(30, "AP-0030", "b2b_discount", "DH-0007", status="pending")
    t_b2b.payload["requested_discount_pct"] = 15
    t_b2b_cancel = _make_approval_ticket(31, "AP-0031", "b2b_discount", "DH-0008", status="pending")
    t_b2b_cancel.payload["requested_discount_pct"] = 10
    o7 = SimpleNamespace(
        id=7,
        order_code="DH-0007",
        payment_status="pending",
        order_status="refund_approved",
        subtotal=10_000_000,
        discount=0,
        total=10_000_000,
        items=[{"sku": "KB-001", "qty": 5}],
    )
    o8 = SimpleNamespace(
        id=8,
        order_code="DH-0008",
        payment_status="pending",
        order_status="cancelled",
        subtotal=5_000_000,
        discount=0,
        total=5_000_000,
        items=[{"sku": "KB-001", "qty": 2}],
    )
    session = _FakeApprovalSession(tickets=[t_b2b, t_b2b_cancel], orders=[o7, o8], products=[])
    monkeypatch.setattr("app.api.approvals.SessionLocal", lambda: session)

    transport = httpx.ASGITransport(app=app)
    async with _approval_client(transport) as client:
        resp = await client.post(
            "/api/approvals/AP-0030/approve",
            json={"reviewer_note": "Duyệt chiết khấu 15%", "approved_discount_pct": 15},
        )
        assert resp.status_code == 200
        assert resp.json()["order_updated"] is False
        assert o7.discount == 0
        assert o7.total == 10_000_000

        resp2 = await client.post(
            "/api/approvals/AP-0031/approve",
            json={"reviewer_note": "Duyệt chiết khấu 10%", "approved_discount_pct": 10},
        )
        assert resp2.status_code == 200
        assert resp2.json()["order_updated"] is False
        assert o8.discount == 0
        assert o8.total == 5_000_000


@pytest.mark.asyncio
async def test_excess_transfer_approval_or_rejection_never_mutates_paid_order_or_stock(
    monkeypatch: pytest.MonkeyPatch,
):
    t_over_approve = _make_approval_ticket(
        40, "AP-0040", "receipt_review", "DH-0009", status="pending"
    )
    t_over_approve.payload["excess_transfer"] = True
    t_over_reject = _make_approval_ticket(
        41, "AP-0041", "receipt_review", "DH-0009", status="pending"
    )
    t_over_reject.payload["excess_transfer"] = True
    o9 = SimpleNamespace(
        id=9,
        order_code="DH-0009",
        payment_status="paid",
        order_status="confirmed",
        items=[{"sku": "KB-001", "qty": 2}],
    )
    p_kb = SimpleNamespace(sku="KB-001", stock=10)
    session = _FakeApprovalSession(
        tickets=[t_over_approve, t_over_reject],
        orders=[o9],
        products=[p_kb],
    )
    monkeypatch.setattr("app.api.approvals.SessionLocal", lambda: session)

    transport = httpx.ASGITransport(app=app)
    async with _approval_client(transport) as client:
        r_app = await client.post("/api/approvals/AP-0040/approve", json={})
        assert r_app.status_code == 200
        assert r_app.json()["order_updated"] is False
        assert o9.payment_status == "paid"
        assert o9.order_status == "confirmed"
        assert p_kb.stock == 10

        r_rej = await client.post("/api/approvals/AP-0041/reject", json={})
        assert r_rej.status_code == 200
        assert r_rej.json()["order_updated"] is False
        assert o9.payment_status == "paid"
        assert o9.order_status == "confirmed"
        assert p_kb.stock == 10


def _make_unmatched_ticket(tid: int, code: str, amount: int, tx_ref: str) -> Ticket:
    ticket = _make_approval_ticket(tid, code, "receipt_review", None)
    ticket.payload.update(
        {
            "unmatched_transfer": True,
            "transfer": {
                "tx_ref": tx_ref,
                "amount": amount,
                "content": "158705867080-DH-0039-CHUYEN TIEN",
                "received_at": datetime.now(UTC).isoformat(),
            },
        }
    )
    return ticket


def _pending_order(code: str, total: int, **kw: object) -> SimpleNamespace:
    base: dict[str, object] = {
        "id": 37,
        "order_code": code,
        "total": total,
        "payment_status": "pending",
        "order_status": "created",
        "items": [{"sku": "TST-001", "qty": 1}],
    }
    base.update(kw)
    return SimpleNamespace(**base)


def _executed_sql(session: _FakeApprovalSession) -> list[str]:
    from sqlalchemy.dialects import postgresql

    out = []
    for stmt in session.executed_stmts:
        try:
            out.append(str(stmt.compile(dialect=postgresql.dialect())))
        except Exception:
            out.append("")
    return out


@pytest.mark.asyncio
async def test_owner_assigns_unmatched_transfer_to_order(monkeypatch: pytest.MonkeyPatch):
    unmatched = _make_unmatched_ticket(60, "AP-0060", 2_000, "SEPAY-9001")
    claim = _make_approval_ticket(61, "AP-0061", "receipt_review", "DH-0037")
    order = _pending_order("DH-0037", 2_000)
    session = _FakeApprovalSession(tickets=[unmatched, claim], orders=[order])
    monkeypatch.setattr("app.api.approvals.SessionLocal", lambda: session)

    transport = httpx.ASGITransport(app=app)
    async with _approval_client(transport) as client:
        r = await client.post(
            "/api/approvals/AP-0060/approve",
            json={"assign_order_code": "dh0037", "reviewer_note": "Khớp sao kê MoMo"},
        )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["order_updated"] is True
    assert body["approval"]["order_code"] == "DH-0037"
    assert body["approval"]["status"] == "approved"
    assert body["approval"]["transfer"]["tx_ref"] == "SEPAY-9001"
    assert order.payment_status == "paid"
    assert order.order_status == "confirmed"
    # The customer's own "I already paid" ticket for that order is closed automatically.
    assert claim.status == "approved"
    sqls = _executed_sql(session)
    assert any("pg_advisory_xact_lock" in s for s in sqls)
    assert any(s.startswith("UPDATE payment_receipts") for s in sqls)


@pytest.mark.asyncio
async def test_owner_assign_unmatched_transfer_guards(monkeypatch: pytest.MonkeyPatch):
    unmatched = _make_unmatched_ticket(70, "AP-0070", 2_000, "SEPAY-9002")
    wrong_total = _pending_order("DH-0040", 1_890_000, id=40)
    paid = _pending_order(
        "DH-0041", 2_000, id=41, payment_status="paid", order_status="confirmed"
    )
    cancelled = _pending_order("DH-0042", 2_000, id=42, order_status="cancelled")
    session = _FakeApprovalSession(tickets=[unmatched], orders=[wrong_total, paid, cancelled])
    monkeypatch.setattr("app.api.approvals.SessionLocal", lambda: session)

    transport = httpx.ASGITransport(app=app)
    async with _approval_client(transport) as client:
        r_missing = await client.post("/api/approvals/AP-0070/approve", json={})
        assert r_missing.status_code == 400
        r_bad = await client.post(
            "/api/approvals/AP-0070/approve", json={"assign_order_code": "abc"}
        )
        assert r_bad.status_code == 400
        r_404 = await client.post(
            "/api/approvals/AP-0070/approve", json={"assign_order_code": "DH-0999"}
        )
        assert r_404.status_code == 404
        r_amount = await client.post(
            "/api/approvals/AP-0070/approve", json={"assign_order_code": "DH-0040"}
        )
        assert r_amount.status_code == 409
        assert "lệch" in r_amount.json()["detail"]
        r_paid = await client.post(
            "/api/approvals/AP-0070/approve", json={"assign_order_code": "DH-0041"}
        )
        assert r_paid.status_code == 409
        r_cancel = await client.post(
            "/api/approvals/AP-0070/approve", json={"assign_order_code": "DH-0042"}
        )
        assert r_cancel.status_code == 409

    # Nothing was mutated by any rejected attempt.
    assert unmatched.status == "pending"
    assert unmatched.order_code is None
    assert wrong_total.payment_status == "pending"
    assert cancelled.payment_status == "pending"


@pytest.mark.asyncio
async def test_owner_assign_keeps_earlier_mismatch_review_open(monkeypatch: pytest.MonkeyPatch):
    """Order already in review_required from an earlier wrong-amount transfer: settling it with
    the unmatched transfer must keep that earlier review open so the extra money is refunded."""
    unmatched = _make_unmatched_ticket(80, "AP-0080", 2_000, "SEPAY-9003")
    mismatch = _make_approval_ticket(81, "AP-0081", "receipt_review", "DH-0036")
    order = _pending_order("DH-0036", 2_000, id=36, payment_status="review_required")
    session = _FakeApprovalSession(tickets=[unmatched, mismatch], orders=[order])
    monkeypatch.setattr("app.api.approvals.SessionLocal", lambda: session)

    transport = httpx.ASGITransport(app=app)
    async with _approval_client(transport) as client:
        r = await client.post(
            "/api/approvals/AP-0080/approve", json={"assign_order_code": "DH-0036"}
        )
    assert r.status_code == 200, r.text
    assert order.payment_status == "paid"
    assert mismatch.status == "pending"
    assert any("SEPAY-9003" in c["text"] for c in mismatch.comments)


@pytest.mark.asyncio
async def test_owner_rejects_unmatched_transfer_touches_no_order(
    monkeypatch: pytest.MonkeyPatch,
):
    unmatched = _make_unmatched_ticket(90, "AP-0090", 2_000, "SEPAY-9004")
    order = _pending_order("DH-0037", 2_000)
    session = _FakeApprovalSession(tickets=[unmatched], orders=[order])
    monkeypatch.setattr("app.api.approvals.SessionLocal", lambda: session)

    transport = httpx.ASGITransport(app=app)
    async with _approval_client(transport) as client:
        r = await client.post(
            "/api/approvals/AP-0090/reject",
            json={"reviewer_note": "Đã hoàn tiền cho khách", "assign_order_code": "DH-0037"},
        )
    assert r.status_code == 200
    assert r.json()["order_updated"] is False
    assert unmatched.status == "rejected"
    assert unmatched.order_code is None
    assert order.payment_status == "pending"


@pytest.mark.asyncio
async def test_customer_receipt_claim_records_unmatched_candidates_privately(
    monkeypatch: pytest.MonkeyPatch,
):
    unmatched = _make_unmatched_ticket(100, "AP-0100", 2_000, "SEPAY-9005")
    other_amount = _make_unmatched_ticket(101, "AP-0101", 9_000, "SEPAY-9006")
    order = _pending_order("DH-0037", 2_000)
    session = _FakeApprovalSession(
        tickets=[unmatched, other_amount], orders=[order], next_ticket_id=102
    )
    monkeypatch.setattr("app.agent.tools.approvals.SessionLocal", lambda: session)

    out = await request_owner_approval.ainvoke(
        {
            "kind": "receipt_review",
            "order_code": "DH-0037",
            "summary": "Khách báo đã chuyển 2.000đ lúc 16:34 nhưng ghi nhầm nội dung DH-0039.",
        }
    )
    assert out["ok"] is True
    claim = next(t for t in session.tickets if t.order_code == "DH-0037")
    assert [c["tx_ref"] for c in claim.payload["candidate_transfers"]] == ["SEPAY-9005"]
    # Other customers' transfer details never reach the LLM / customer-facing artifact.
    assert "SEPAY-9005" not in str(out)
    assert "AP-0100" not in str(out)


@pytest.mark.asyncio
async def test_approvals_list_drops_stale_candidates(monkeypatch: pytest.MonkeyPatch):
    """Suggestions are snapshots: a transfer already assigned/rejected (or deleted) and an order
    already paid must not keep showing up as candidates on other tickets."""
    open_transfer = _make_unmatched_ticket(200, "AP-0200", 2_000, "SEPAY-A")
    decided_transfer = _make_unmatched_ticket(201, "AP-0201", 2_000, "SEPAY-B")
    decided_transfer.status = "approved"
    claim = _make_approval_ticket(210, "AP-0210", "receipt_review", "DH-0201")
    claim.payload["candidate_transfers"] = [
        {"approval_code": "AP-0200", "tx_ref": "SEPAY-A", "amount": 2_000, "received_at": None},
        {"approval_code": "AP-0201", "tx_ref": "SEPAY-B", "amount": 2_000, "received_at": None},
        {"approval_code": "AP-0299", "tx_ref": "GONE", "amount": 2_000, "received_at": None},
    ]
    open_transfer.payload["candidate_orders"] = [
        {"order_code": "DH-0201", "total": 2_000, "created_at": None, "claim_code": None},
        {"order_code": "DH-0202", "total": 2_000, "created_at": None, "claim_code": None},
        {"order_code": "DH-0203", "total": 2_000, "created_at": None, "claim_code": None},
    ]
    session = _FakeApprovalSession(
        tickets=[open_transfer, decided_transfer, claim],
        orders=[
            _pending_order("DH-0201", 2_000, id=201),
            _pending_order("DH-0202", 2_000, id=202, payment_status="paid",
                           order_status="confirmed"),
        ],
    )
    monkeypatch.setattr("app.api.approvals.SessionLocal", lambda: session)

    transport = httpx.ASGITransport(app=app)
    async with _approval_client(transport) as client:
        r = await client.get("/api/approvals", params={"status": "pending"})
    assert r.status_code == 200
    items = {i["code"]: i for i in r.json()["items"]}
    assert [c["tx_ref"] for c in items["AP-0210"]["candidate_transfers"]] == ["SEPAY-A"]
    assert [c["order_code"] for c in items["AP-0200"]["candidate_orders"]] == ["DH-0201"]
    # Claim filed after the snapshot is reflected live.
    assert items["AP-0200"]["candidate_orders"][0]["claim_code"] == "AP-0210"


@pytest.mark.asyncio
async def test_approving_claim_with_open_candidate_transfer_is_refused(
    monkeypatch: pytest.MonkeyPatch,
):
    """Real test 2026-11-25: owner approved the customer's claim (AP-0111) instead of the
    unmatched transfer (AP-0110). The order became paid while the money stayed unlinked.
    While a candidate transfer is still open, the claim must be settled through it."""
    unmatched = _make_unmatched_ticket(300, "AP-0300", 2_000, "SEPAY-300")
    claim = _make_approval_ticket(301, "AP-0301", "receipt_review", "DH-0135")
    claim.payload["candidate_transfers"] = [
        {"approval_code": "AP-0300", "tx_ref": "SEPAY-300", "amount": 2_000, "received_at": None}
    ]
    order = _pending_order("DH-0135", 2_000, id=135)
    session = _FakeApprovalSession(tickets=[unmatched, claim], orders=[order])
    monkeypatch.setattr("app.api.approvals.SessionLocal", lambda: session)

    transport = httpx.ASGITransport(app=app)
    async with _approval_client(transport) as client:
        r = await client.post("/api/approvals/AP-0301/approve", json={})
        assert r.status_code == 409
        assert "AP-0300" in r.json()["detail"]
        assert claim.status == "pending"
        assert order.payment_status == "pending"

        # Owner decides the transfer is someone else's and refunds it -> claim can be approved.
        r_rej = await client.post("/api/approvals/AP-0300/reject", json={})
        assert r_rej.status_code == 200
        r_ok = await client.post("/api/approvals/AP-0301/approve", json={})
        assert r_ok.status_code == 200
        assert order.payment_status == "paid"


@pytest.mark.asyncio
async def test_assign_order_code_only_for_unmatched_transfer_tickets(
    monkeypatch: pytest.MonkeyPatch,
):
    claim = _make_approval_ticket(310, "AP-0310", "receipt_review", "DH-0135")
    order = _pending_order("DH-0135", 2_000, id=135)
    session = _FakeApprovalSession(tickets=[claim], orders=[order])
    monkeypatch.setattr("app.api.approvals.SessionLocal", lambda: session)

    transport = httpx.ASGITransport(app=app)
    async with _approval_client(transport) as client:
        r = await client.post(
            "/api/approvals/AP-0310/approve", json={"assign_order_code": "DH-0135"}
        )
    assert r.status_code == 400
    assert "assign_order_code" in r.json()["detail"]
    assert claim.status == "pending"
    assert order.payment_status == "pending"
