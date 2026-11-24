from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest

from app.agent.tools.approvals import request_owner_approval
from app.api.chat import _summarize_tool_output
from app.guardrails.checks import ToolRecord, run_guardrails
from app.main import app
from app.models import Order, Ticket
from app.services.approval_core import (
    ApprovalRequestInput,
    compute_order_updates_for_decision,
    format_approval_code,
    normalize_approval_code,
    normalize_approval_kind,
    prepare_approval_request,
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


def test_prepare_approval_request():
    data, err = prepare_approval_request("unknown", "Cần duyệt")
    assert data is None and err is not None and err["error"] == "INVALID_APPROVAL_KIND"

    data, err = prepare_approval_request("b2b_discount", "   ")
    assert data is None and err is not None and err["error"] == "MISSING_SUMMARY"

    data, err = prepare_approval_request("b2b_discount", "Giảm 15%", order_code="BAD-1")
    assert data is None and err is not None and err["error"] == "INVALID_ORDER_CODE"

    for bad_pct in (0, -5, 101):
        data, err = prepare_approval_request(
            "b2b_discount", "Giảm sâu", requested_discount_pct=bad_pct
        )
        assert data is None and err is not None and err["error"] == "INVALID_DISCOUNT_PCT"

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
    def __init__(self, rows: list[object]):
        self._rows = rows

    def scalars(self) -> _FakeScalarResult:
        return _FakeScalarResult(self._rows)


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
    if left_name == "code" and right_val is not None:
        return ticket.code == right_val
    if left_name == "status" and isinstance(right_val, str):
        return ticket.status == right_val
    if left_name == "status" and isinstance(right_val, (list, tuple, set)):
        return ticket.status in right_val
    if left_name == "order_code" and right_val is not None:
        return ticket.order_code == right_val
    if getattr(getattr(left, "left", None), "name", None) == "payload":
        actual = (ticket.payload or {}).get("approval_kind")
        if right.__class__.__name__ == "Null":
            return actual is None
        return actual == right_val
    return True


class _FakeApprovalSession:
    def __init__(
        self,
        tickets: list[Ticket] | None = None,
        orders: list[SimpleNamespace] | None = None,
        next_ticket_id: int = 1,
        exc: Exception | None = None,
    ):
        self.tickets = tickets if tickets is not None else []
        self.orders = orders if orders is not None else []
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
        col_desc = getattr(stmt, "column_descriptions", None) or []
        entity = col_desc[0].get("entity") if col_desc else None
        if entity is Ticket:
            rows = [t for t in self.tickets if t.kind == "approval"]
            for crit in getattr(stmt, "_where_criteria", ()):
                rows = [t for t in rows if _match_ticket_clause(t, crit)]
            return _FakeResult(list(reversed(rows)))
        if entity is Order:
            rows = list(self.orders)
            for crit in getattr(stmt, "_where_criteria", ()):
                left_name = getattr(getattr(crit, "left", None), "name", None)
                right_val = getattr(getattr(crit, "right", None), "value", None)
                if left_name == "order_code" and right_val is not None:
                    rows = [o for o in rows if o.order_code == right_val]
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
    session = _FakeApprovalSession(next_ticket_id=1)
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


async def test_request_owner_approval_db_error(monkeypatch: pytest.MonkeyPatch):
    session = _FakeApprovalSession(exc=RuntimeError("db down"))
    monkeypatch.setattr("app.agent.tools.approvals.SessionLocal", lambda: session)

    res = await request_owner_approval.ainvoke(
        {"kind": "refund_exception", "summary": "Khách xin đổi hàng ngày thứ 10"}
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
    session = _FakeApprovalSession(tickets=[seeded], next_ticket_id=3)
    monkeypatch.setattr("app.agent.tools.approvals.SessionLocal", lambda: session)

    merged = await request_owner_approval.ainvoke(
        {
            "kind": "b2b_discount",
            "summary": "NovaTech nhắc duyệt 15% cho đơn DH-0002",
            "order_code": "DH-0002",
            "requested_discount_pct": 15,
        }
    )
    assert merged["ok"] is True
    assert merged["action"] == "updated"
    assert merged["code"] == "AP-0001"
    assert merged["approval"]["approval_kind"] == "b2b_discount"
    assert merged["approval"]["requested_discount_pct"] == 15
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
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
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
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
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
