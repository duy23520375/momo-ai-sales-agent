from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage
from sqlalchemy.dialects import postgresql

from app.agent.tools import payments as receipt_tool
from app.api.chat import _extract_tool_artifacts, _summarize_tool_output
from app.config import settings
from app.guardrails.checks import ToolRecord, check_receipt_replay, run_guardrails
from app.main import app
from app.models import PaymentReceipt, Ticket
from app.services.payment_webhook_core import reconcile_incoming_transfer_in_session
from app.services.receipt_core import (
    ReceiptExtraction,
    extract_receipt_from_image,
    verify_and_reconcile_receipt_in_session,
)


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


class _FakeReceiptSession:
    def __init__(
        self,
        orders: list[Any] | None = None,
        tickets: list[Any] | None = None,
        receipts: list[Any] | None = None,
    ) -> None:
        self.orders = list(orders or [])
        self.tickets = list(tickets or [])
        self.receipts_by_tx: dict[str, Any] = {}
        for r in receipts or []:
            self.receipts_by_tx[str(r.tx_ref)] = r
        self.compiled_sql: list[str] = []
        self._next_id = 50

    async def __aenter__(self) -> "_FakeReceiptSession":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False

    def begin(self) -> _FakeBeginCtx:
        return _FakeBeginCtx()

    def add(self, obj: Any) -> None:
        if isinstance(obj, Ticket):
            self.tickets.append(obj)
        elif isinstance(obj, PaymentReceipt):
            self.receipts_by_tx[str(obj.tx_ref)] = obj

    async def flush(self) -> None:
        for t in self.tickets:
            if getattr(t, "id", None) is None:
                self._next_id += 1
                t.id = self._next_id

    async def execute(self, stmt: Any) -> _FakeExecResult:
        sql = str(
            stmt.compile(
                dialect=postgresql.dialect(),
                compile_kwargs={"literal_binds": True},
            )
        )
        self.compiled_sql.append(sql)

        if "INSERT INTO payment_receipts" in sql:
            params = stmt.compile(dialect=postgresql.dialect()).params
            tx_ref = str(params.get("tx_ref", ""))
            if tx_ref in self.receipts_by_tx:
                return _FakeExecResult([])
            self._next_id += 1
            self.receipts_by_tx[tx_ref] = SimpleNamespace(
                id=self._next_id,
                order_code=params.get("order_code"),
                tx_ref=tx_ref,
                amount=params.get("amount"),
                content=params.get("content", ""),
                risk_status=params.get("risk_status", "valid"),
                risk_reason=params.get("risk_reason", ""),
            )
            return _FakeExecResult([self._next_id])

        if "FROM payment_receipts" in sql:
            matched: list[Any] = []
            for tx_ref, row in self.receipts_by_tx.items():
                if f"'{tx_ref}'" in sql:
                    matched.append(row)
                elif getattr(row, "order_code", None) and f"'{row.order_code}'" in sql:
                    if "risk_status" not in sql or f"'{row.risk_status}'" in sql:
                        matched.append(row)
            return _FakeExecResult(matched)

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


def _make_order(code: str = "DH-0005", total: int = 2_280_000, **kw: Any) -> SimpleNamespace:
    base: dict[str, Any] = {
        "id": 5,
        "order_code": code,
        "subtotal": total,
        "discount": 0,
        "total": total,
        "payment_method": "vietqr",
        "installment_months": None,
        "payment_status": "pending",
        "order_status": "created",
        "items": [{"sku": "KB-001", "name": "KeyFlow K2 Pro", "qty": 1, "unit_price": total}],
    }
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.mark.parametrize(
    ("image_ref", "simulation_enabled", "webhook_key", "expected_payment_status"),
    [
        ("img_receipt_fixture", False, "", "review_required"),
        ("img_receipt_fixture", True, "", "review_required"),
        ("sample:bill_valid_DH0005.png", False, "", "review_required"),
        ("sample:bill_valid_DH0005.png", True, "test-webhook-key", "review_required"),
        ("sample:bill_valid_DH0005.png", True, "", "paid"),
    ],
)
async def test_receipt_tool_settles_only_explicit_offline_demo_fixture(
    monkeypatch: pytest.MonkeyPatch,
    image_ref: str,
    simulation_enabled: bool,
    webhook_key: str,
    expected_payment_status: str,
) -> None:
    order = _make_order()
    session = _FakeReceiptSession(orders=[order])
    monkeypatch.setattr(settings, "llm_mode", "mock")
    monkeypatch.setattr(settings, "allow_payment_simulation", simulation_enabled)
    monkeypatch.setattr(settings, "payment_webhook_api_key", webhook_key)
    monkeypatch.setattr(receipt_tool, "SessionLocal", lambda: session)
    monkeypatch.setattr("app.services.receipt_core.SessionLocal", lambda: session)
    monkeypatch.setattr(
        receipt_tool,
        "load_image_data_url",
        lambda ref: (SimpleNamespace(image_ref=ref), "data:image/png;base64,AA=="),
    )

    result = await receipt_tool.verify_payment_receipt.ainvoke({
        "order_code": "DH-0005", "image_ref": image_ref,
    })

    assert result["ok"] is True
    assert result["payment_status"] == expected_payment_status
    assert order.payment_status == expected_payment_status
    assert result["risk_status"] == (
        "valid" if expected_payment_status == "paid" else "pending_bank"
    )


@pytest.mark.asyncio
async def test_valid_receipt_marks_order_paid_with_lock_order(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "llm_mode", "mock")
    order = _make_order("DH-0005", 2_280_000)
    session = _FakeReceiptSession(orders=[order])
    extracted = await extract_receipt_from_image(
        "sample:bill_valid_DH0005.png", "data:image/png;base64,AA=="
    )
    assert extracted.is_receipt is True
    assert extracted.tx_ref == "FT263280005999"
    assert extracted.amount == 2_280_000

    res = await verify_and_reconcile_receipt_in_session(
        session,
        order_code="DH-0005",
        image_ref="sample:bill_valid_DH0005.png",
        extracted=extracted,
        require_bank_webhook=False,
    )
    assert res["ok"] is True
    assert res["risk_status"] == "valid"
    assert res["payment_status"] == "paid"
    assert order.payment_status == "paid"
    assert order.order_status == "confirmed"
    assert session.receipts_by_tx["FT263280005999"].risk_status == "valid"

    lock_idx = next(i for i, s in enumerate(session.compiled_sql) if "pg_advisory_xact_lock" in s)
    ticket_idx = next(
        i for i, s in enumerate(session.compiled_sql) if "FROM tickets" in s and "FOR UPDATE" in s
    )
    order_idx = next(
        i for i, s in enumerate(session.compiled_sql) if "FROM orders" in s and "FOR UPDATE" in s
    )
    assert lock_idx < ticket_idx < order_idx


@pytest.mark.asyncio
async def test_wrong_amount_receipt_flags_review_required_and_creates_approval():
    order = _make_order("DH-0005", 2_280_000)
    session = _FakeReceiptSession(orders=[order])
    extracted = ReceiptExtraction(
        is_receipt=True,
        tx_ref="FT263280005888",
        amount=1_280_000,
        receiver_account="0000000000",
        memo="DH-0005",
        status="Giao dịch thành công",
    )
    res = await verify_and_reconcile_receipt_in_session(
        session,
        order_code="DH-0005",
        image_ref="sample:bill_wrong_amount_DH0005.png",
        extracted=extracted,
        require_bank_webhook=False,
    )
    assert res["ok"] is True
    assert res["risk_status"] == "amount_mismatch"
    assert order.payment_status == "review_required"
    assert order.order_status == "created"
    assert res["approval_code"] and res["approval_code"].startswith("AP-")
    assert session.receipts_by_tx["FT263280005888"].risk_status == "amount_mismatch"


@pytest.mark.asyncio
async def test_duplicate_txref_replay_blocked_without_mutating_prior_order():
    order_1 = _make_order("DH-0001", 1_890_000, payment_status="paid", order_status="delivered")
    order_5 = _make_order("DH-0005", 2_280_000)
    prior_receipt = SimpleNamespace(
        id=1,
        order_code="DH-0001",
        tx_ref="FT263280001001",
        amount=1_890_000,
        content="DH-0001",
        risk_status="valid",
        risk_reason="",
    )
    session = _FakeReceiptSession(orders=[order_1, order_5], receipts=[prior_receipt])
    extracted = ReceiptExtraction(
        is_receipt=True,
        tx_ref="FT263280001001",
        amount=2_280_000,
        receiver_account="0000000000",
        memo="DH-0005",
        status="Giao dịch thành công",
    )
    res = await verify_and_reconcile_receipt_in_session(
        session,
        order_code="DH-0005",
        image_ref="sample:bill_duplicate_txref.png",
        extracted=extracted,
        require_bank_webhook=False,
    )
    assert res["ok"] is True
    assert res["risk_status"] == "duplicate_tx_ref"
    assert order_5.payment_status == "review_required"
    assert res["approval_code"] and res["approval_code"].startswith("AP-")
    assert session.receipts_by_tx["FT263280001001"].order_code == "DH-0001"


@pytest.mark.asyncio
async def test_memo_mismatch_attaches_candidate_transfers_for_owner():
    order = _make_order("DH-0037", 2_000)
    unmatched_ticket = Ticket(
        id=60,
        code="AP-0060",
        kind="approval",
        order_code=None,
        status="pending",
        priority="high",
        summary="Unmatched transfer",
        payload={
            "approval_kind": "receipt_review",
            "unmatched_transfer": True,
            "transfer": {
                "tx_ref": "SEPAY-9001",
                "amount": 2_000,
                "content": "chuyen nham ma",
                "received_at": "2026-11-26T00:00:00+00:00",
            },
        },
        comments=[],
    )
    session = _FakeReceiptSession(orders=[order], tickets=[unmatched_ticket])
    extracted = ReceiptExtraction(
        is_receipt=True,
        tx_ref="FT263280099001",
        amount=2_000,
        receiver_account="0000000000",
        memo="mua ban phim",
        status="Giao dịch thành công",
    )
    res = await verify_and_reconcile_receipt_in_session(
        session,
        order_code="DH-0037",
        image_ref="img_abc123def456789012345678",
        extracted=extracted,
        require_bank_webhook=False,
    )
    assert res["ok"] is True
    assert res["risk_status"] == "memo_mismatch"
    assert order.payment_status == "review_required"
    ticket = next(t for t in session.tickets if t.order_code == "DH-0037")
    assert [c["tx_ref"] for c in ticket.payload["candidate_transfers"]] == ["SEPAY-9001"]
    assert "SEPAY-9001" not in str(res)


@pytest.mark.asyncio
async def test_receiver_account_mismatch_flags_review_required(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "shop_account_no", "0123456789")
    order = _make_order("DH-0005", 2_280_000)
    session = _FakeReceiptSession(orders=[order])
    extracted = ReceiptExtraction(
        is_receipt=True,
        tx_ref="FT263280005777",
        amount=2_280_000,
        receiver_account="9999888877",
        memo="DH-0005",
        status="Giao dịch thành công",
    )
    res = await verify_and_reconcile_receipt_in_session(
        session,
        order_code="DH-0005",
        image_ref="img_00112233445566778899aabb",
        extracted=extracted,
        require_bank_webhook=False,
    )
    assert res["ok"] is True
    assert res["risk_status"] == "account_mismatch"
    assert order.payment_status == "review_required"
    assert res["approval_code"] is not None


@pytest.mark.asyncio
async def test_non_receipt_vs_unreadable_and_tampered_images():
    order = _make_order("DH-0005", 2_280_000)
    session = _FakeReceiptSession(orders=[order])

    not_receipt = await verify_and_reconcile_receipt_in_session(
        session,
        order_code="DH-0005",
        image_ref="sample:desk_setup_sample.png",
        extracted=ReceiptExtraction(is_receipt=False),
        require_bank_webhook=False,
    )
    assert not_receipt["ok"] is False
    assert not_receipt["error"] == "NOT_A_RECEIPT"
    assert order.payment_status == "pending"
    assert session.tickets == []

    unreadable = await verify_and_reconcile_receipt_in_session(
        session,
        order_code="DH-0005",
        image_ref="img_blurry1234567890123456",
        extracted=ReceiptExtraction(is_receipt=True, is_readable=False),
        require_bank_webhook=False,
    )
    assert unreadable["ok"] is True
    assert unreadable["risk_status"] == "unreadable"
    assert order.payment_status == "review_required"
    assert unreadable["approval_code"] is not None

    order2 = _make_order("DH-0008", 500_000)
    session2 = _FakeReceiptSession(orders=[order2])
    tampered = await verify_and_reconcile_receipt_in_session(
        session2,
        order_code="DH-0008",
        image_ref="img_edited1234567890123456",
        extracted=ReceiptExtraction(
            is_receipt=True,
            tamper_suspected=True,
            tx_ref="FT999999999",
            amount=500_000,
            memo="DH-0008",
        ),
        require_bank_webhook=False,
    )
    assert tampered["ok"] is True
    assert tampered["risk_status"] == "tampered"
    assert order2.payment_status == "review_required"
    assert tampered["approval_code"] is not None


@pytest.mark.asyncio
async def test_hybrid_two_way_sepay_blocks_image_only_paid_and_auto_approves_when_bank_arrives():
    order = _make_order("DH-0010", 1_890_000)
    session = _FakeReceiptSession(orders=[order])
    extracted = ReceiptExtraction(
        is_receipt=True,
        tx_ref="FT263280010111",
        amount=1_890_000,
        receiver_account="0000000000",
        memo="DH-0010",
        status="Giao dịch thành công",
    )
    res = await verify_and_reconcile_receipt_in_session(
        session,
        order_code="DH-0010",
        image_ref="img_uploaded0123456789abcdef",
        extracted=extracted,
        require_bank_webhook=True,
    )
    assert res["ok"] is True
    assert res["risk_status"] == "pending_bank"
    assert order.payment_status == "review_required"
    assert order.order_status == "created"
    ap_code = res["approval_code"]
    assert ap_code is not None
    ap_ticket = next(t for t in session.tickets if t.code == ap_code)
    assert ap_ticket.payload.get("awaiting_bank_webhook") is True

    # Real SePay webhook arrives later -> order becomes paid + confirmed AND waiting AP closes!
    webhook_res = await reconcile_incoming_transfer_in_session(
        session,
        tx_ref="SEPAY-8801",
        transfer_amount=1_890_000,
        content="DH-0010 [REF:FT263280010111]",
    )
    assert webhook_res["risk_status"] == "valid"
    assert order.payment_status == "paid"
    assert order.order_status == "confirmed"
    assert ap_ticket.status == "approved"


@pytest.mark.asyncio
async def test_already_paid_order_and_artifacts_and_guardrail_and_sse_e2e(
    monkeypatch: pytest.MonkeyPatch,
):
    paid_order = _make_order("DH-0011", 500_000, payment_status="paid", order_status="confirmed")
    session = _FakeReceiptSession(orders=[paid_order])
    res_paid = await verify_and_reconcile_receipt_in_session(
        session,
        order_code="DH-0011",
        image_ref="img_paid123456789012345678",
        extracted=ReceiptExtraction(
            is_receipt=True,
            tx_ref="FT263280011222",
            amount=500_000,
            memo="DH-0011",
        ),
        require_bank_webhook=True,
    )
    assert res_paid["ok"] is True
    assert res_paid["risk_status"] == "valid"
    assert res_paid["already_paid"] is True
    assert len(_extract_tool_artifacts("verify_payment_receipt", True, res_paid)) == 1
    assert _summarize_tool_output("verify_payment_receipt", True, res_paid) == "Đối soát DH-0011"

    # Guardrail #4: check_receipt_replay blocks "biên lai hợp lệ" when risk_status != "valid"
    bad_rec = ToolRecord(
        name="verify_payment_receipt",
        ok=True,
        output={"ok": True, "order_code": "DH-0005", "risk_status": "duplicate_tx_ref"},
    )
    v = check_receipt_replay("Dạ biên lai hợp lệ rồi anh ạ.", [bad_rec])
    assert v is not None and v.code == "replay_receipt"
    assert check_receipt_replay("Biên lai chưa hợp lệ do trùng mã giao dịch.", [bad_rec]) is None
    assert run_guardrails("Dạ biên lai hợp lệ ạ.", [bad_rec])

    # E2E /api/chat/stream with mock LLM & sample:bill_valid_DH0005.png
    monkeypatch.setattr(settings, "llm_mode", "mock")
    monkeypatch.setattr(settings, "payment_webhook_api_key", "")
    monkeypatch.setattr(settings, "allow_payment_simulation", True)
    order_5 = _make_order("DH-0005", 2_280_000)
    e2e_session = _FakeReceiptSession(orders=[order_5])
    monkeypatch.setattr("app.agent.tools.payments.SessionLocal", lambda: e2e_session)
    monkeypatch.setattr("app.services.receipt_core.SessionLocal", lambda: e2e_session)

    async def _noop_save(**_kwargs: Any) -> None:
        return None

    monkeypatch.setattr("app.api.chat.save_chat_turn", _noop_save)
    # Build minimal graph? Live endpoint uses get_graph(); patch resolve_image_ref only if needed.
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/chat/stream",
            json={
                "session_id": "s-receipt-e2e-1",
                "message": "Kiểm tra ảnh biên lai đơn DH-0005 giúp mình",
                "image_ref": "sample:bill_valid_DH0005.png",
            },
        )
    assert resp.status_code == 200
    assert '"name": "verify_payment_receipt"' in resp.text
    assert '"ok": true' in resp.text
    assert '"passed": true' in resp.text
    assert order_5.payment_status == "paid"
    assert isinstance(AIMessage(content="ok"), AIMessage)


def test_parse_receipt_ocr_response_strips_fences_and_parses_vnd_amount():
    from app.services.receipt_core import parse_receipt_ocr_response

    raw = """```json
    {
      "is_receipt": true,
      "is_readable": true,
      "tamper_suspected": false,
      "tx_ref": "FT263280005999",
      "amount": "2.280.000 VNĐ",
      "bank_name": "MB Bank",
      "receiver_account": "0123456789",
      "receiver_name": "TECHDESK",
      "transfer_time": "26/11/2026 10:00:00",
      "memo": "DH0005",
      "status": "Thành công"
    }
    ```"""
    parsed = parse_receipt_ocr_response(raw)
    assert parsed.is_receipt is True
    assert parsed.amount == 2_280_000
    assert parsed.tx_ref == "FT263280005999"
    assert parsed.memo == "DH0005"
