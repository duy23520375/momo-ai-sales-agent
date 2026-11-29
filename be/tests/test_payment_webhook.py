import re
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from sqlalchemy.dialects import postgresql

from app.agent.graph import build_graph
from app.guardrails.checks import ToolRecord, run_guardrails
from app.main import app
from app.models import Ticket
from app.services.payment_webhook_core import (
    extract_order_code_from_transfer,
    reconcile_incoming_transfer_in_session,
)


@pytest.mark.parametrize(
    ("content", "code_hint", "expected"),
    [
        ("MBVCB.889123.DH-0012.CT tu 0900000000", None, "DH-0012"),
        # NAPAS 247 banks frequently strip '-' or replace with space
        ("CUSTOMER DH0012 FT2632998123", None, "DH-0012"),
        ("chuyen khoan dh-12 mua ban phim", None, "DH-0012"),
        ("chuyen khoan dh 0012 mua ban phim", None, "DH-0012"),
        ("IBFT dh_0005 thanh toan", None, "DH-0005"),
        ("Noi dung khong co ma", "DH0099", "DH-0099"),
        # Must NOT false-match "DH 2 cái", product codes, zero order, or random strings
        ("Mua DH 2 cai va chuot MS-001", None, None),
        ("DH-0000 rồi mới tới DH-0015", None, "DH-0015"),
        ("Model DH12 giá rẻ", None, None),
        ("DH-0000", None, None),
        ("", None, None),
    ],
)
def test_extract_order_code_from_transfer_matrix(
    content: str, code_hint: str | None, expected: str | None
):
    assert extract_order_code_from_transfer(content, code_hint) == expected


class _FakeScalarResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def first(self) -> Any:
        return self._items[0] if self._items else None

    def all(self) -> list[Any]:
        return list(self._items)


class _FakeExecResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalars(self) -> _FakeScalarResult:
        return _FakeScalarResult(self._items)

    def first(self) -> Any:
        return self._items[0] if self._items else None


class _FakeBeginCtx:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False


class _FakeWebhookSession:
    def __init__(
        self,
        orders: list[Any] | None = None,
        tickets: list[Any] | None = None,
        chat_traces: dict[str, list[dict[str, Any]]] | None = None,
    ) -> None:
        self.orders = list(orders or [])
        self.tickets = list(tickets or [])
        self.chat_traces = dict(chat_traces or {})
        self.receipts_by_tx: dict[str, dict[str, Any]] = {}
        self.compiled_sql: list[str] = []
        self._next_id = 50

    async def __aenter__(self) -> "_FakeWebhookSession":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False

    def begin(self) -> _FakeBeginCtx:
        return _FakeBeginCtx()

    def add(self, obj: Any) -> None:
        if isinstance(obj, Ticket):
            self.tickets.append(obj)

    async def flush(self) -> None:
        for t in self.tickets:
            if getattr(t, "id", None) is None:
                self._next_id += 1
                t.id = self._next_id

    async def rollback(self) -> None:
        return None

    async def execute(self, stmt: Any) -> _FakeExecResult:
        sql = str(
            stmt.compile(
                dialect=postgresql.dialect(),
                compile_kwargs={"literal_binds": True},
            )
        )
        self.compiled_sql.append(sql)

        if "INSERT INTO payment_receipts" in sql:
            # Extract tx_ref from compiled INSERT
            params = stmt.compile(dialect=postgresql.dialect()).params
            tx_ref = str(params.get("tx_ref", ""))
            if tx_ref in self.receipts_by_tx:
                return _FakeExecResult([])
            self._next_id += 1
            self.receipts_by_tx[tx_ref] = dict(params)
            return _FakeExecResult([self._next_id])

        if "FROM chat_messages" in sql:
            for sid, traces in self.chat_traces.items():
                if f"'{sid}'" in sql:
                    return _FakeExecResult(traces)
            return _FakeExecResult([])

        if "FROM orders" in sql and "orders.created_at >=" in sql:
            # Candidate suggestions for an unmatched transfer (same amount, pending, 48h).
            from datetime import UTC, datetime, timedelta

            amount_match = re.search(r"orders\.total = (\d+)", sql)
            amount = int(amount_match.group(1)) if amount_match else -1
            since = datetime.now(UTC) - timedelta(hours=48)
            cands = [
                o
                for o in self.orders
                if o.total == amount
                and o.payment_status == "pending"
                and o.order_status == "created"
                and getattr(o, "payment_method", "vietqr") != "cod"
                and getattr(o, "created_at", None) is not None
                and o.created_at >= since
            ]
            cands.sort(key=lambda o: o.created_at, reverse=True)
            return _FakeExecResult(cands[:5])

        if "FROM orders" in sql:
            for order in self.orders:
                if f"'{order.order_code}'" in sql:
                    return _FakeExecResult([order])
            return _FakeExecResult([])

        if "FROM tickets" in sql and "order_code IS NULL" in sql:
            unlinked = [
                t
                for t in self.tickets
                if t.kind == "approval" and t.status in {"pending", "open"} and not t.order_code
            ]
            return _FakeExecResult(list(reversed(unlinked)))

        if "FROM tickets" in sql:
            matched = [
                t
                for t in self.tickets
                if t.kind == "approval"
                and t.status in {"pending", "open"}
                and t.order_code
                and f"'{t.order_code}'" in sql
            ]
            return _FakeExecResult(matched)

        return _FakeExecResult([])


@pytest.mark.asyncio
async def test_reconcile_transfer_truth_table_and_sql_locks():
    o_valid = SimpleNamespace(
        order_code="DH-0012",
        payment_status="pending",
        order_status="created",
        payment_method="vietqr",
        total=1_890_000,
    )
    open_review = Ticket(
        id=9,
        code="AP-0009",
        kind="approval",
        order_code="DH-0012",
        status="pending",
        priority="high",
        summary="Bill mờ trước đó",
        payload={"approval_kind": "receipt_review", "requested_discount_pct": None},
        comments=[],
    )
    o_mismatch = SimpleNamespace(
        order_code="DH-0013",
        payment_status="pending",
        order_status="created",
        payment_method="vietqr",
        total=1_890_000,
    )
    o_refunded = SimpleNamespace(
        order_code="DH-0014",
        payment_status="pending",
        order_status="refund_approved",
        payment_method="vietqr",
        total=1_890_000,
    )
    session = _FakeWebhookSession(
        orders=[o_valid, o_mismatch, o_refunded],
        tickets=[open_review],
    )

    # 1. Exact amount + NAPAS stripped hyphen ('DH0012') -> paid + confirmed + closes AP-0009
    res_ok = await reconcile_incoming_transfer_in_session(
        session,
        tx_ref="SEPAY-1001",
        transfer_amount=1_890_000,
        content="MBVCB.99812.DH0012.CT tu KHACH HANG DEMO",
    )
    assert res_ok["ok"] is True
    assert res_ok["duplicate"] is False
    assert res_ok["order_updated"] is True
    assert o_valid.payment_status == "paid"
    assert o_valid.order_status == "confirmed"
    assert open_review.status == "approved"
    # Verify deadlock-free lock order: FROM tickets FOR UPDATE before FROM orders FOR UPDATE
    first_ticket_lock = next(
        i for i, s in enumerate(session.compiled_sql) if "FROM tickets" in s and "FOR UPDATE" in s
    )
    first_order_lock = next(
        i for i, s in enumerate(session.compiled_sql) if "FROM orders" in s and "FOR UPDATE" in s
    )
    assert first_ticket_lock < first_order_lock
    assert any("ON CONFLICT (tx_ref) DO NOTHING" in s for s in session.compiled_sql)

    # 2. Replay same tx_ref -> idempotent duplicate, no state change or ticket created
    res_dup = await reconcile_incoming_transfer_in_session(
        session,
        tx_ref="SEPAY-1001",
        transfer_amount=1_890_000,
        content="MBVCB.99812.DH0012",
    )
    assert res_dup["duplicate"] is True
    assert res_dup["order_updated"] is False

    # 3. Second distinct transfer on already-paid order -> overpaid + excess_transfer AP ticket;
    # order stays paid+confirmed and ticket carries excess_transfer=True (no stock/order mutation).
    res_over = await reconcile_incoming_transfer_in_session(
        session,
        tx_ref="SEPAY-1002",
        transfer_amount=1_890_000,
        content="Chuyen nham lan 2 DH-0012",
    )
    assert res_over["risk_status"] == "overpaid"
    assert res_over["order_updated"] is False
    assert res_over["approval_code"] == "AP-0053"
    over_ticket = next(t for t in session.tickets if t.code == "AP-0053")
    assert over_ticket.payload["approval_kind"] == "receipt_review"
    assert over_ticket.payload["excess_transfer"] is True
    assert o_valid.payment_status == "paid"
    assert o_valid.order_status == "confirmed"

    # 4. Underpayment -> review_required + AP receipt_review ticket; subsequent full payment
    # marks order paid+confirmed while keeping the AP ticket OPEN to review the extra partial sum!
    res_short = await reconcile_incoming_transfer_in_session(
        session,
        tx_ref="SEPAY-1003",
        transfer_amount=1_000_000,
        content="Thanh toan DH-0013",
    )
    assert res_short["risk_status"] == "amount_mismatch"
    assert res_short["order_updated"] is True
    assert o_mismatch.payment_status == "review_required"
    assert o_mismatch.order_status == "created"
    mismatch_ap_code = res_short["approval_code"]
    assert mismatch_ap_code is not None

    res_full_after_short = await reconcile_incoming_transfer_in_session(
        session,
        tx_ref="SEPAY-1003B",
        transfer_amount=1_890_000,
        content="Thanh toan du DH-0013",
    )
    assert res_full_after_short["risk_status"] == "valid"
    assert o_mismatch.payment_status == "paid"
    assert o_mismatch.order_status == "confirmed"
    mismatch_ticket = next(t for t in session.tickets if t.code == mismatch_ap_code)
    assert mismatch_ticket.status == "pending"

    # 5. Late transfer on refunded/cancelled order -> NEVER marks paid, opens refund_exception
    res_ref = await reconcile_incoming_transfer_in_session(
        session,
        tx_ref="SEPAY-1004",
        transfer_amount=1_890_000,
        content="DH-0014",
    )
    assert res_ref["risk_status"] == "refund_needed"
    assert res_ref["order_updated"] is False
    assert o_refunded.payment_status == "pending"
    assert o_refunded.order_status == "refund_approved"
    assert res_ref["approval_code"] is not None

    # 6. Transfer without any DH code -> unmatched receipt recorded safely
    res_unmatched = await reconcile_incoming_transfer_in_session(
        session,
        tx_ref="SEPAY-1005",
        transfer_amount=500_000,
        content="Chuc mung sinh nhat",
    )
    assert res_unmatched["risk_status"] == "unmatched"
    assert res_unmatched["order_updated"] is False


@pytest.mark.asyncio
async def test_sepay_webhook_auth_outgoing_filter_and_zero_pii_status_api(
    monkeypatch: pytest.MonkeyPatch,
):
    from app.config import settings
    from app.db import get_session

    order_row = SimpleNamespace(
        order_code="DH-0025",
        order_status="created",
        payment_status="pending",
        payment_method="vietqr",
        total=1_890_000,
        discount=210_000,
        shipping_address="99 Địa Chỉ Bí Mật",
    )
    fake_session = _FakeWebhookSession(
        orders=[order_row],
        chat_traces={
            "sess-owner-25": [{"artifacts": [{"type": "qr", "order_code": "DH-0025"}]}]
        },
    )

    async def _override_get_session():
        yield fake_session

    app.dependency_overrides[get_session] = _override_get_session
    monkeypatch.setattr("app.services.payment_webhook_core.SessionLocal", lambda: fake_session)

    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 503 when webhook key not configured
            monkeypatch.setattr(settings, "payment_webhook_api_key", "")
            r503 = await client.post("/api/webhooks/sepay", json={"id": 1, "transferAmount": 100})
            assert r503.status_code == 503

            # 401 when wrong key
            monkeypatch.setattr(settings, "payment_webhook_api_key", "super-secret-key")
            r401 = await client.post(
                "/api/webhooks/sepay",
                headers={"Authorization": "Apikey wrong"},
                json={"id": 1, "transferAmount": 100},
            )
            assert r401.status_code == 401

            # Outgoing transfer ('out') ignored safely
            r_out = await client.post(
                "/api/webhooks/sepay",
                headers={"Authorization": "Apikey super-secret-key"},
                json={
                    "id": 2,
                    "transferType": "out",
                    "transferAmount": 1_890_000,
                    "content": "DH0025",
                },
            )
            assert r_out.status_code == 200
            assert r_out.json()["ignored"] is True
            assert order_row.payment_status == "pending"

            # Valid incoming SePay webhook marks DH-0025 paid + confirmed
            r_in = await client.post(
                "/api/webhooks/sepay",
                headers={"Authorization": "Apikey super-secret-key"},
                json={
                    "id": 9901,
                    "gateway": "MBBank",
                    "transferType": "in",
                    "transferAmount": 1_890_000,
                    "content": "MBVCB.123.DH0025.CT",
                },
            )
            assert r_in.status_code == 200
            assert r_in.json()["payment_status"] == "paid"
            assert r_in.json()["order_status"] == "confirmed"

            # Session-bound payment-status blocks strangers (404) & returns zero-PII to owner
            r_stranger = await client.get(
                "/api/orders/DH-0025/payment-status?session_id=sess-stranger"
            )
            assert r_stranger.status_code == 404

            r_status = await client.get(
                "/api/orders/DH-0025/payment-status?session_id=sess-owner-25"
            )
            assert r_status.status_code == 200
            status_body = r_status.json()
            assert status_body["payment_status"] == "paid"
            assert status_body["order_status"] == "confirmed"
            assert status_body["discount"] == 210_000
            assert "shipping_address" not in status_body
            assert "phone" not in status_body
            assert "items" not in status_body

            # Simulation returns 403 when disabled
            monkeypatch.setattr(settings, "allow_payment_simulation", False)
            r_sim_403 = await client.post(
                "/api/orders/DH-0025/simulate-payment",
                json={"session_id": "sess-owner-25"},
            )
            assert r_sim_403.status_code == 403
    finally:
        app.dependency_overrides.pop(get_session, None)


@pytest.mark.asyncio
async def test_agent_and_guardrail_recognize_webhook_paid_order_in_session():
    """Once an order created in this session flips to payment_status='paid' via webhook,
    the agent receives live paid context AND guardrail allows confirming payment received!
    """
    live_paid = False
    seen_system_prompts: list[str] = []

    @tool
    async def stub_calculate_quote() -> dict[str, Any]:
        """Stub quote."""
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
        """Stub order."""
        return {"ok": True, "order_code": "DH-0088", "total": 1_890_000}

    stub_create_order_with_qr.name = "create_order_with_qr"

    async def _fake_fetcher(codes: set[str]) -> dict[str, dict[str, Any]]:
        if "DH-0088" in codes:
            return {
                "DH-0088": {
                    "payment_status": "paid" if live_paid else "pending",
                    "order_status": "confirmed" if live_paid else "created",
                    "total": 1_890_000,
                }
            }
        return {}

    class _AwareLLM:
        def __init__(self) -> None:
            self.step = 0

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.step += 1
            seen_system_prompts.append(str(messages[0].content))
            if self.step == 1:
                return AIMessage(
                    content="",
                    tool_calls=[{"name": "calculate_quote", "args": {}, "id": "q-w1"}],
                )
            if self.step == 2:
                return AIMessage(content="Tổng đơn KB-001 là 1.890.000đ. Anh/chị xác nhận nhé?")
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
                            "id": "o-w1",
                        }
                    ],
                )
            if self.step == 4:
                return AIMessage(content="Dạ em đã tạo đơn DH-0088, mời anh/chị quét VietQR ạ.")
            return AIMessage(
                content=(
                    "Dạ shop đã nhận được thanh toán cho đơn DH-0088 (1.890.000đ) "
                    "và đang chuẩn bị đóng gói giao hàng ạ!"
                )
            )

    graph = build_graph(
        llm=_AwareLLM(),
        tools_by_name={
            "calculate_quote": stub_calculate_quote,
            "create_order_with_qr": stub_create_order_with_qr,
        },
        order_status_fetcher=_fake_fetcher,
    )
    cfg = {"configurable": {"thread_id": "thread-webhook-aware"}, "recursion_limit": 25}

    await graph.ainvoke(
        {"messages": [HumanMessage(content="Mua 1 KB-001")], "turn_id": "t-1", "guard_retries": 0},
        config=cfg,
    )
    await graph.ainvoke(
        {"messages": [HumanMessage(content="OK chốt")], "turn_id": "t-2", "guard_retries": 0},
        config=cfg,
    )

    # Before webhook: claiming payment received MUST still be blocked by guardrail!
    v_before = run_guardrails(
        "Shop đã nhận được thanh toán thành công ạ.",
        [],
        session_records=[ToolRecord("create_order_with_qr", True, {"order_code": "DH-0088"})],
        verified_paid_orders=set(),
    )
    assert any(v.code == "fabricated_action" for v in v_before)

    # Multi-order M1 regression: if DH-0088 is paid but DH-0089 is unpaid, claiming DH-0089 paid
    # MUST be blocked while claiming DH-0088 paid passes!
    v_wrong_dh = run_guardrails(
        "Đơn DH-0089 đã thanh toán thành công ạ.",
        [],
        session_records=[
            ToolRecord("create_order_with_qr", True, {"order_code": "DH-0088"}),
            ToolRecord("create_order_with_qr", True, {"order_code": "DH-0089"}),
        ],
        verified_paid_orders={"DH-0088"},
        verified_unpaid_orders={"DH-0089"},
    )
    assert any(v.code == "fabricated_action" for v in v_wrong_dh)

    v_right_dh = run_guardrails(
        "Đơn DH-0088 đã thanh toán thành công ạ.",
        [],
        session_records=[
            ToolRecord("create_order_with_qr", True, {"order_code": "DH-0088"}),
            ToolRecord("create_order_with_qr", True, {"order_code": "DH-0089"}),
        ],
        verified_paid_orders={"DH-0088"},
        verified_unpaid_orders={"DH-0089"},
    )
    assert v_right_dh == []

    # Webhook arrives -> live_paid becomes True -> Turn 3 bot confirms payment & passes guardrail!
    live_paid = True
    t3 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Mình chuyển khoản rồi, shop nhận được chưa?")],
            "turn_id": "t-3",
            "guard_retries": 0,
        },
        config=cfg,
    )
    assert t3["guard_result"]["passed"] is True
    assert "ĐÃ NHẬN ĐỦ 1.890.000₫" in seen_system_prompts[-1]


def test_live_paid_context_tells_agent_not_to_request_receipt():
    """Regression: live GLM saw 'ĐÃ NHẬN ĐỦ' but still asked for a receipt because the prompt's
    anti-fabrication rule forbade confirming payment without a current-turn tool call.
    """
    from app.agent.graph import _format_live_order_context
    from app.agent.prompts import build_system_prompt

    paid_ctx = _format_live_order_context(
        {"DH-0010": {"payment_status": "paid", "order_status": "confirmed", "total": 1_890_000}}
    )
    assert "ĐÃ NHẬN ĐỦ 1.890.000₫" in paid_ctx
    assert "KHÔNG yêu cầu khách gửi biên lai" in paid_ctx

    pending_ctx = _format_live_order_context(
        {"DH-0011": {"payment_status": "pending", "order_status": "created", "total": 500_000}}
    )
    assert "Chưa ghi nhận tiền" in pending_ctx
    assert "biên lai" in pending_ctx

    prompt = build_system_prompt()
    # The live status block must be an explicit exception to the anti-fabrication rule.
    assert "TRẠNG THÁI ĐƠN HÀNG THỜI GIAN THỰC" in prompt
    assert "ngoại lệ" in prompt.lower()


@pytest.mark.asyncio
async def test_reconcile_serializes_per_order_with_advisory_lock_before_ticket_lock():
    """PR #32 review #2: two concurrent webhooks for an order with no approval ticket yet both
    read an empty ticket list under READ COMMITTED. A per-order transaction advisory lock taken
    BEFORE `SELECT tickets FOR UPDATE` makes the second webhook read tickets after the first
    commits, while keeping the Ticket -> Order lock order shared with approvals.py.
    """
    order = SimpleNamespace(
        order_code="DH-0031",
        payment_status="pending",
        order_status="created",
        payment_method="vietqr",
        total=500_000,
    )
    session = _FakeWebhookSession(orders=[order])
    await reconcile_incoming_transfer_in_session(
        session, tx_ref="SEPAY-3101", transfer_amount=100_000, content="DH0031"
    )
    sqls = session.compiled_sql
    lock_idx = next(i for i, s in enumerate(sqls) if "pg_advisory_xact_lock" in s)
    ticket_idx = next(i for i, s in enumerate(sqls) if "FROM tickets" in s)
    order_idx = next(i for i, s in enumerate(sqls) if "FROM orders" in s)
    assert lock_idx < ticket_idx < order_idx
    assert "order_payment:DH-0031" in sqls[lock_idx]


@pytest.mark.asyncio
async def test_reconcile_unmatched_transfer_takes_no_advisory_lock():
    session = _FakeWebhookSession()
    res = await reconcile_incoming_transfer_in_session(
        session, tx_ref="SEPAY-3102", transfer_amount=100_000, content="chuyen tien an trua"
    )
    assert res["risk_status"] == "unmatched"
    assert not any("pg_advisory_xact_lock" in s for s in session.compiled_sql)


@pytest.mark.asyncio
async def test_sepay_webhook_ignores_transfer_into_other_bank_account(
    monkeypatch: pytest.MonkeyPatch,
):
    """PR #32 review #3: a SePay account may link several bank accounts; a transfer into a
    different account carrying 'DHxxxx' must not mark the TechDesk order paid.
    """
    from app.config import settings

    order_row = SimpleNamespace(
        order_code="DH-0026",
        order_status="created",
        payment_status="pending",
        payment_method="vietqr",
        total=2_000,
    )
    fake_session = _FakeWebhookSession(orders=[order_row])
    monkeypatch.setattr("app.services.payment_webhook_core.SessionLocal", lambda: fake_session)
    monkeypatch.setattr(settings, "payment_webhook_api_key", "k")
    monkeypatch.setattr(settings, "shop_account_no", "0123456789")
    headers = {"Authorization": "Apikey k"}
    base = {"transferType": "in", "transferAmount": 2_000, "content": "DH0026"}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_other = await client.post(
            "/api/webhooks/sepay",
            headers=headers,
            json={**base, "id": 7001, "accountNumber": "9999999999"},
        )
        assert r_other.status_code == 200
        assert r_other.json()["ignored"] is True
        assert order_row.payment_status == "pending"
        assert fake_session.receipts_by_tx == {}

        r_shop = await client.post(
            "/api/webhooks/sepay",
            headers=headers,
            json={**base, "id": 7002, "accountNumber": " 0123 456 789 "},
        )
        assert r_shop.json()["payment_status"] == "paid"

    # Unconfigured demo account number (default 0000000000) keeps accepting any account.
    order_row.payment_status = "pending"
    monkeypatch.setattr(settings, "shop_account_no", "0000000000")
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_demo = await client.post(
            "/api/webhooks/sepay",
            headers=headers,
            json={**base, "id": 7003, "accountNumber": "9999999999"},
        )
        assert r_demo.json()["payment_status"] == "paid"


@pytest.mark.asyncio
async def test_unmatched_transfer_opens_owner_ticket_once_without_order():
    """A transfer whose content has no valid order code (or a non-existent one) must alert the
    owner with a receipt_review ticket that is NOT linked to any order (customers never see it).
    """
    session = _FakeWebhookSession()
    res = await reconcile_incoming_transfer_in_session(
        session,
        tx_ref="SEPAY-4001",
        transfer_amount=2_000,
        content="158705867080-DH-0039-CHUYEN TIEN-MOMO",
    )
    assert res["risk_status"] == "unmatched"
    assert res["order_updated"] is False
    assert res["approval_code"] and res["approval_code"].startswith("AP-")
    assert len(session.tickets) == 1
    ticket = session.tickets[0]
    assert ticket.order_code is None
    assert ticket.kind == "approval" and ticket.status == "pending"
    assert ticket.priority == "high"
    assert ticket.payload["approval_kind"] == "receipt_review"
    assert ticket.payload["unmatched_transfer"] is True
    assert ticket.payload["transfer"]["tx_ref"] == "SEPAY-4001"
    assert ticket.payload["transfer"]["amount"] == 2_000
    assert "2.000₫" in ticket.summary and "DH-0039" in ticket.summary

    # Same SePay retry -> duplicate receipt, no second ticket.
    dup = await reconcile_incoming_transfer_in_session(
        session,
        tx_ref="SEPAY-4001",
        transfer_amount=2_000,
        content="158705867080-DH-0039-CHUYEN TIEN-MOMO",
    )
    assert dup["duplicate"] is True
    assert len(session.tickets) == 1

    # No order code at all.
    res2 = await reconcile_incoming_transfer_in_session(
        session, tx_ref="SEPAY-4002", transfer_amount=50_000, content="chuyen tien an trua"
    )
    assert res2["risk_status"] == "unmatched"
    assert len(session.tickets) == 2
    assert session.tickets[1].order_code is None


@pytest.mark.asyncio
async def test_list_unmatched_transfer_candidates_filters_by_amount():
    from app.services.payment_webhook_core import list_unmatched_transfer_candidates

    session = _FakeWebhookSession()
    await reconcile_incoming_transfer_in_session(
        session, tx_ref="SEPAY-4101", transfer_amount=2_000, content="sai noi dung"
    )
    await reconcile_incoming_transfer_in_session(
        session, tx_ref="SEPAY-4102", transfer_amount=9_000, content="sai noi dung khac"
    )
    cands = await list_unmatched_transfer_candidates(session, amount=2_000)
    assert [c["tx_ref"] for c in cands] == ["SEPAY-4101"]
    assert cands[0]["approval_code"].startswith("AP-")
    assert cands[0]["amount"] == 2_000


def test_pending_context_and_prompt_route_wrong_content_claims_to_owner():
    from app.agent.graph import _format_live_order_context
    from app.agent.prompts import build_system_prompt

    pending_ctx = _format_live_order_context(
        {"DH-0037": {"payment_status": "pending", "order_status": "created", "total": 2_000}}
    )
    assert "request_owner_approval" in pending_ctx
    assert "receipt_review" in pending_ctx
    prompt = build_system_prompt()
    assert 'kind="receipt_review"' in prompt
    assert "nội dung" in prompt and "không nói đã nhận tiền" in prompt


def _order_ns(code: str, total: int, *, hours_ago: float = 1, **kw: Any) -> SimpleNamespace:
    from datetime import UTC, datetime, timedelta

    base: dict[str, Any] = {
        "order_code": code,
        "total": total,
        "payment_status": "pending",
        "order_status": "created",
        "payment_method": "vietqr",
        "created_at": datetime.now(UTC) - timedelta(hours=hours_ago),
    }
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.mark.asyncio
async def test_unmatched_transfer_suggests_same_amount_pending_orders_for_owner():
    """Owner can settle a wrong-content transfer without waiting for the customer: the ticket
    lists recent pending bank-transfer orders with exactly that amount (newest first)."""
    newest = _order_ns("DH-0052", 2_000, hours_ago=0.5)
    older = _order_ns("DH-0051", 2_000, hours_ago=5)
    session = _FakeWebhookSession(
        orders=[
            older,
            newest,
            _order_ns("DH-0053", 9_000),  # different amount
            _order_ns("DH-0054", 2_000, payment_status="paid", order_status="confirmed"),
            _order_ns("DH-0055", 2_000, order_status="cancelled"),
            _order_ns("DH-0056", 2_000, payment_method="cod"),
            _order_ns("DH-0057", 2_000, hours_ago=72),  # outside the 48h window
        ]
    )
    res = await reconcile_incoming_transfer_in_session(
        session, tx_ref="SEPAY-5001", transfer_amount=2_000, content="CHUYEN TIEN DH-0999"
    )
    assert res["risk_status"] == "unmatched"
    ticket = session.tickets[-1]
    cands = ticket.payload["candidate_orders"]
    assert [c["order_code"] for c in cands] == ["DH-0052", "DH-0051"]
    assert all(c["claim_code"] is None for c in cands)
    assert "DH-0052" in ticket.summary and "DH-0051" in ticket.summary
    # Suggestions only: nothing is settled automatically.
    assert newest.payment_status == "pending" and older.payment_status == "pending"


@pytest.mark.asyncio
async def test_unmatched_transfer_links_to_earlier_customer_claim():
    """Customer said "I paid" BEFORE the wrong-content transfer arrived: the transfer is
    attached to their claim ticket and the suggestion is flagged with that claim."""
    from datetime import UTC, datetime

    order = _order_ns("DH-0061", 2_000)
    claim = Ticket(
        id=7,
        code="AP-0007",
        kind="approval",
        order_code="DH-0061",
        status="pending",
        priority="high",
        summary="Khách báo đã chuyển 2.000đ nhưng ghi nhầm nội dung",
        payload={"approval_kind": "receipt_review", "requested_discount_pct": None},
        comments=[],
        created_at=datetime.now(UTC),
    )
    session = _FakeWebhookSession(orders=[order], tickets=[claim])
    res = await reconcile_incoming_transfer_in_session(
        session, tx_ref="SEPAY-5101", transfer_amount=2_000, content="ck nham noi dung"
    )
    unmatched_code = res["approval_code"]
    unmatched = next(t for t in session.tickets if t.code == unmatched_code)
    assert unmatched.payload["candidate_orders"] == [
        {
            "order_code": "DH-0061",
            "total": 2_000,
            "created_at": order.created_at.isoformat(),
            "claim_code": "AP-0007",
        }
    ]
    assert "AP-0007" in unmatched.summary
    assert [c["tx_ref"] for c in claim.payload["candidate_transfers"]] == ["SEPAY-5101"]
    assert claim.payload["candidate_transfers"][0]["approval_code"] == unmatched_code
    assert any(unmatched_code in c["text"] for c in claim.comments)
    assert claim.status == "pending"  # never auto-approved
    assert order.payment_status == "pending"
