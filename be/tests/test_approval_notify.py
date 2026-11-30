from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver

from app.agent.graph import build_graph
from app.models import ChatMessage, ChatSession, Order, Product, Ticket
from app.services import approval_notify
from app.services.approval_notify import (
    NOTIFIED_KEY,
    DecisionNotice,
    compose_decision_message,
    stage_decision_notices,
    sync_agent_memory,
)


def _ticket(**overrides: Any) -> Ticket:
    base: dict[str, Any] = {
        "id": 7,
        "code": "AP-0007",
        "kind": "approval",
        "order_code": None,
        "status": "approved",
        "priority": "normal",
        "summary": "Giỏ hàng xin duyệt: KB-001 × 15. Xin giảm 15%",
        "payload": {
            "approval_kind": "b2b_discount",
            "requested_discount_pct": 15,
            "approved_discount_pct": 15,
            "draft_session_id": "chat-1",
            "draft_items": {"KB-001": 15},
        },
        "comments": [],
        "created_at": datetime.now(UTC),
    }
    base.update(overrides)
    return Ticket(**base)


def _order(**overrides: Any) -> SimpleNamespace:
    base: dict[str, Any] = {
        "order_code": "DH-0030",
        "order_status": "created",
        "payment_status": "pending",
        "payment_method": "vietqr",
        "installment_months": None,
        "subtotal": 28_350_000,
        "discount": 4_252_500,
        "total": 24_097_500,
        "items": [{"sku": "KB-001", "qty": 15}],
    }
    base.update(overrides)
    return SimpleNamespace(**base)


QUOTE = {
    "type": "quote",
    "lines": [{"sku": "KB-001", "name": "KB", "qty": 15, "unit_price": 1_890_000,
               "line_total": 28_350_000}],
    "subtotal": 28_350_000,
    "discount": 4_252_500,
    "total": 24_097_500,
    "installment": None,
    "warnings": [],
}


def test_approved_draft_discount_returns_discounted_quote_and_code():
    text, artifacts = compose_decision_message(_ticket(), draft_quote=QUOTE)

    assert "AP-0007" in text and "15%" in text
    assert "24.097.500₫" in text and "4.252.500₫" in text
    approval, quote = artifacts
    assert approval["type"] == "approval" and approval["status"] == "approved"
    assert approval["approved_discount_pct"] == 15
    assert quote["type"] == "quote"
    assert quote["approval_code"] == "AP-0007"
    assert quote["approved_discount_pct"] == 15
    assert quote["total"] == 24_097_500


def test_approved_order_discount_sends_updated_order_and_qr():
    qr = {"type": "qr", "order_code": "DH-0030", "amount": 24_097_500, "url": "https://x"}
    ticket = _ticket(order_code="DH-0030", payload={
        "approval_kind": "b2b_discount", "requested_discount_pct": 15,
        "approved_discount_pct": 15,
    })
    text, artifacts = compose_decision_message(ticket, order=_order(), qr_artifact=qr)

    assert "DH-0030" in text and "24.097.500₫" in text and "VietQR" in text
    assert [a["type"] for a in artifacts] == ["approval", "order", "qr"]
    assert artifacts[1]["total"] == 24_097_500


def test_approved_order_without_payment_details_does_not_invite_transfer():
    ticket = _ticket(status="approved")
    qr = {"type": "qr", "order_code": "DH-0030", "amount": 24_097_500, "url": ""}
    message, artifacts = compose_decision_message(ticket, order=_order(), qr_artifact=qr)

    assert "Vui lòng chờ" in message
    assert "quét" not in message and "khi nhận hàng" not in message
    assert artifacts[-1] == qr


def test_approved_discount_on_paid_order_does_not_promise_new_price():
    ticket = _ticket(order_code="DH-0002", payload={
        "approval_kind": "b2b_discount", "approved_discount_pct": 12,
    })
    text, artifacts = compose_decision_message(
        ticket, order=_order(order_code="DH-0002", payment_status="paid")
    )
    assert "không đổi giá lại" in text
    assert [a["type"] for a in artifacts] == ["approval"]


def test_rejected_draft_discount_falls_back_to_standard_quote():
    standard = {**QUOTE, "discount": 1_417_500, "total": 26_932_500}
    ticket = _ticket(status="rejected", payload={
        "approval_kind": "b2b_discount", "requested_discount_pct": 15,
        "draft_items": {"KB-001": 15},
    })
    text, artifacts = compose_decision_message(ticket, draft_quote=standard)

    assert "chưa thể duyệt mức chiết khấu 15%" in text
    assert "26.932.500₫" in text
    assert artifacts[0]["status"] == "rejected"
    assert artifacts[1]["total"] == 26_932_500 and "approval_code" not in artifacts[1]


@pytest.mark.parametrize(
    ("kind", "status", "needle"),
    [
        ("receipt_review", "approved", "xác nhận thanh toán"),
        ("receipt_review", "rejected", "chưa đối chiếu được"),
        ("refund_exception", "approved", "chấp thuận"),
        ("refund_exception", "rejected", "chưa thể chấp thuận"),
    ],
)
def test_other_kinds_have_customer_facing_messages(kind: str, status: str, needle: str):
    ticket = _ticket(order_code="DH-0005", status=status, payload={"approval_kind": kind})
    text, artifacts = compose_decision_message(
        ticket, order=_order(order_code="DH-0005", payment_status="paid")
    )
    assert needle in text and "DH-0005" in text and "AP-0007" in text
    assert artifacts[0]["approval_kind"] == kind


class _Rows:
    def __init__(self, rows: list[Any]):
        self._rows = rows

    def scalars(self) -> "_Rows":
        return self

    def all(self) -> list[Any]:
        return self._rows

    def first(self) -> Any:
        return self._rows[0] if self._rows else None


class _NotifySession:
    def __init__(self, *, shown_in: list[str], products: list[Any], orders: list[Any]):
        self.shown_in = shown_in
        self.products = products
        self.orders = orders
        self.added: list[Any] = []
        self.updates = 0

    async def execute(self, stmt: Any) -> _Rows:
        desc = getattr(stmt, "column_descriptions", None)
        if desc is None:
            self.updates += 1
            return _Rows([])
        entity = desc[0].get("entity")
        if entity is ChatMessage:
            return _Rows(list(self.shown_in))
        if entity is ChatSession:
            return _Rows([])
        if entity is Product:
            return _Rows(list(self.products))
        if entity is Order:
            return _Rows(list(self.orders))
        return _Rows([])

    def add(self, obj: Any) -> None:
        self.added.append(obj)


async def test_stage_writes_proactive_message_once_per_session():
    product = SimpleNamespace(
        sku="KB-001", name="Bàn phím KB", price=1_890_000, stock=40,
        wholesale_min_qty=10, wholesale_discount_pct=5,
    )
    session = _NotifySession(shown_in=["chat-1", "chat-2"], products=[product], orders=[])
    ticket = _ticket()

    notices = await stage_decision_notices(session, ticket)

    assert [n.session_id for n in notices] == ["chat-1", "chat-2"]
    assert len(session.added) == 2
    msg = session.added[0]
    assert msg.role == "assistant" and msg.trace["proactive"] is True
    quote = next(a for a in msg.trace["artifacts"] if a["type"] == "quote")
    # 15 × 1.890.000 = 28.350.000; owner's 15% replaces the automatic 5% wholesale discount.
    assert quote["subtotal"] == 28_350_000
    assert quote["discount"] == 4_252_500
    assert quote["total"] == 24_097_500
    assert ticket.payload[NOTIFIED_KEY]
    assert session.updates == 1

    # Idempotent: a retried webhook / double click never messages the customer twice.
    assert await stage_decision_notices(session, ticket) == []
    assert len(session.added) == 2


async def test_stage_skips_pending_tickets_and_tickets_without_chat():
    session = _NotifySession(shown_in=[], products=[], orders=[])
    assert await stage_decision_notices(session, _ticket(status="pending")) == []
    assert await stage_decision_notices(session, _ticket(payload={"approval_kind": "x"})) == []
    assert session.added == []


async def test_sync_agent_memory_appends_message_to_checkpoint(monkeypatch):
    class _Model:
        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            return AIMessage(content="Dạ em chào anh/chị ạ.")

    graph = build_graph(llm=_Model(), tools_by_name={}, checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "chat-9"}}
    await graph.ainvoke(
        {"messages": [HumanMessage(content="xin chào")], "turn_id": "t1", "guard_retries": 0},
        config=config,
    )
    monkeypatch.setattr("app.agent.graph.get_graph", lambda: graph)

    await sync_agent_memory([DecisionNotice(session_id="chat-9", text="Chủ shop đã duyệt 15%.")])

    state = await graph.aget_state(config)
    assert state.values["messages"][-1].content == "Chủ shop đã duyệt 15%."
    assert state.next == ()

    # The next customer turn runs normally on top of the injected message.
    await graph.ainvoke(
        {"messages": [HumanMessage(content="ok")], "turn_id": "t2", "guard_retries": 0},
        config=config,
    )
    contents = [m.content for m in (await graph.aget_state(config)).values["messages"]]
    assert contents[-3:] == ["Chủ shop đã duyệt 15%.", "ok", "Dạ em chào anh/chị ạ."]


async def test_sync_agent_memory_never_raises(monkeypatch):
    class _Broken:
        async def aupdate_state(self, *args: Any, **kwargs: Any) -> None:
            raise RuntimeError("checkpointer down")

    monkeypatch.setattr("app.agent.graph.get_graph", lambda: _Broken())
    await sync_agent_memory([DecisionNotice(session_id="chat-x", text="hi")])
    assert approval_notify.NOTIFIED_KEY == NOTIFIED_KEY


class _WebhookSession(_NotifySession):
    def __init__(self, ticket: Ticket | None, **kwargs: Any):
        super().__init__(**kwargs)
        self.ticket = ticket

    async def __aenter__(self) -> "_WebhookSession":
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False

    def begin(self) -> "_WebhookSession":
        return self

    async def execute(self, stmt: Any) -> _Rows:
        desc = getattr(stmt, "column_descriptions", None)
        if desc and desc[0].get("entity") is Ticket:
            return _Rows([self.ticket] if self.ticket is not None else [])
        return await super().execute(stmt)


async def _post_webhook(monkeypatch, session: Any, *, key: str | None, code: str = "AP-0007"):
    import httpx
    from pydantic import SecretStr

    from app.config import settings
    from app.main import app

    monkeypatch.setattr(settings, "approval_webhook_api_key", SecretStr("hook-secret"))
    monkeypatch.setattr("app.api.approval_webhook.SessionLocal", lambda: session)
    synced: list[Any] = []

    async def _fake_sync(notices: list[DecisionNotice]) -> None:
        synced.extend(notices)

    monkeypatch.setattr("app.api.approval_webhook.sync_agent_memory", _fake_sync)
    headers = {"Authorization": f"Apikey {key}"} if key else {}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/webhooks/approval-decided", json={"code": code}, headers=headers
        )
    return resp, synced


async def test_approval_webhook_notifies_customer_once(monkeypatch):
    product = SimpleNamespace(
        sku="KB-001", name="Bàn phím KB", price=1_890_000, stock=40,
        wholesale_min_qty=10, wholesale_discount_pct=5,
    )
    ticket = _ticket()
    session = _WebhookSession(ticket, shown_in=["chat-1"], products=[product], orders=[])

    resp, synced = await _post_webhook(monkeypatch, session, key="hook-secret", code="ap-0007")
    assert resp.status_code == 200
    body = resp.json()
    assert body == {
        "ok": True,
        "code": "AP-0007",
        "status": "approved",
        "order_updated": False,
        "already_notified": False,
        "notified_sessions": 1,
    }
    assert [n.session_id for n in synced] == ["chat-1"]
    assert len(session.added) == 1

    again, _ = await _post_webhook(monkeypatch, session, key="hook-secret")
    assert again.json()["already_notified"] is True
    assert again.json()["notified_sessions"] == 0
    assert len(session.added) == 1


async def test_proactive_order_notice_Withholds_totals_and_qr_from_unverified_session():
    order = _order(order_code="DH-0030", customer_id=10)
    ticket = _ticket(
        order_code="DH-0030",
        payload={
            "approval_kind": "b2b_discount",
            "requested_discount_pct": 15,
            "approved_discount_pct": 15,
        },
    )

    class _MixedVerifySession(_NotifySession):
        async def execute(self, stmt: Any) -> _Rows:
            desc = getattr(stmt, "column_descriptions", None)
            if desc is None:
                self.updates += 1
                return _Rows([])
            entity = desc[0].get("entity")
            if entity is ChatSession:
                return _Rows([SimpleNamespace(id="owner-chat", customer_id=10)])
            if entity is ChatMessage:
                # First query asks for distinct session_id strings; second asks for ChatMessage.
                if desc[0].get("type") is not ChatMessage:
                    return _Rows(["attacker-chat", "owner-chat"])
                return _Rows([])
            if entity is Order:
                return _Rows([order])
            return _Rows([])

    session = _MixedVerifySession(shown_in=[], products=[], orders=[order])
    notices = await stage_decision_notices(session, ticket)
    assert [n.session_id for n in notices] == ["attacker-chat", "owner-chat"]

    by_sid = {m.session_id: m for m in session.added}
    attacker_msg = by_sid["attacker-chat"]
    owner_msg = by_sid["owner-chat"]

    # Unverified session gets decision notice ONLY — zero totals, zero order items, zero VietQR!
    assert "24.097.500" not in attacker_msg.content
    assert [a["type"] for a in attacker_msg.trace["artifacts"]] == ["approval"]
    # Verified owner session gets full discounted order + updated VietQR!
    assert "24.097.500₫" in owner_msg.content
    assert [a["type"] for a in owner_msg.trace["artifacts"]] == ["approval", "order", "qr"]


async def test_sync_agent_memory_grounds_proactive_amounts_for_guardrails(monkeypatch):
    replies = iter(
        [
            AIMessage(content="Dạ em chào anh/chị ạ."),
            AIMessage(
                content=(
                    "Dạ theo phiếu AP-0007 đã duyệt, tổng thanh toán của anh/chị còn "
                    "24.097.500₫ (đã giảm 4.252.500₫) cho mã KB-001 ạ."
                )
            ),
        ]
    )

    class _ScriptedModel:
        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            return next(replies)

    graph = build_graph(llm=_ScriptedModel(), tools_by_name={}, checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "chat-grounded"}}
    await graph.ainvoke(
        {"messages": [HumanMessage(content="xin chào")], "turn_id": "t1", "guard_retries": 0},
        config=config,
    )
    monkeypatch.setattr("app.agent.graph.get_graph", lambda: graph)

    await sync_agent_memory(
        [
            DecisionNotice(
                session_id="chat-grounded",
                text="Chủ shop đã duyệt 15%: còn 24.097.500₫.",
                turn_id="proactive-AP-0007",
                grounding={
                    "codes": ["AP-0007"],
                    "skus": ["KB-001"],
                    "amounts": [28_350_000, 4_252_500, 24_097_500],
                },
            )
        ]
    )

    res = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Vậy tổng còn bao nhiêu em?")],
            "turn_id": "t2",
            "guard_retries": 0,
        },
        config=config,
    )
    assert res["guard_result"]["passed"] is True
    assert res["guard_result"]["violations"] == []


async def test_approval_webhook_applies_direct_owner_decision_and_retries_idempotently(
    monkeypatch,
):
    import httpx
    from pydantic import SecretStr

    from app.config import settings
    from app.main import app
    from tests.test_approvals import _FakeApprovalSession

    monkeypatch.setattr(settings, "approval_webhook_api_key", SecretStr("hook-secret"))
    t1 = _ticket(
        id=1,
        code="AP-0001",
        status="pending",
        order_code="DH-0009",
        payload={"approval_kind": "b2b_discount", "requested_discount_pct": 15},
    )
    order = SimpleNamespace(
        order_code="DH-0009",
        subtotal=10_000_000,
        discount=500_000,
        total=9_500_000,
        payment_status="pending",
        order_status="created",
        payment_method="vietqr",
        installment_months=None,
        items=[],
    )
    fake_db = _FakeApprovalSession(tickets=[t1], orders=[order])
    monkeypatch.setattr("app.api.approvals.SessionLocal", lambda: fake_db)
    monkeypatch.setattr("app.api.approval_webhook.SessionLocal", lambda: fake_db)

    async def _fake_stage(_session: Any, ticket: Ticket) -> list[DecisionNotice]:
        payload = dict(ticket.payload or {})
        if payload.get(NOTIFIED_KEY):
            return []
        payload[NOTIFIED_KEY] = "2026-11-29T10:00:00+00:00"
        ticket.payload = payload
        return [DecisionNotice("chat-1", "Đã duyệt 15%")]

    async def _fake_sync(_notices: list[DecisionNotice]) -> None:
        return None

    monkeypatch.setattr("app.api.approvals.stage_decision_notices", _fake_stage)
    monkeypatch.setattr("app.api.approvals.sync_agent_memory", _fake_sync)
    monkeypatch.setattr("app.api.approval_webhook.stage_decision_notices", _fake_stage)
    monkeypatch.setattr("app.api.approval_webhook.sync_agent_memory", _fake_sync)

    headers = {"Authorization": "Apikey hook-secret"}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        first = await client.post(
            "/api/webhooks/approval-decided",
            json={"code": "AP-0001", "decision": "approved", "approved_discount_pct": 15},
            headers=headers,
        )
        retry = await client.post(
            "/api/webhooks/approval-decided",
            json={"code": "AP-0001", "decision": "approved", "approved_discount_pct": 15},
            headers=headers,
        )
        conflict = await client.post(
            "/api/webhooks/approval-decided",
            json={"code": "AP-0001", "decision": "rejected"},
            headers=headers,
        )

    assert first.status_code == 200
    assert first.json() == {
        "ok": True,
        "code": "AP-0001",
        "status": "approved",
        "order_updated": True,
        "already_notified": False,
        "notified_sessions": 1,
    }
    assert order.discount == 1_500_000 and order.total == 8_500_000
    assert retry.status_code == 200 and retry.json()["already_notified"] is True
    assert conflict.status_code == 409


async def test_approval_webhook_guards(monkeypatch):
    pending = _WebhookSession(
        _ticket(status="pending"), shown_in=["chat-1"], products=[], orders=[]
    )
    resp, _ = await _post_webhook(monkeypatch, pending, key=None)
    assert resp.status_code == 401
    resp, _ = await _post_webhook(monkeypatch, pending, key="wrong")
    assert resp.status_code == 401
    resp, _ = await _post_webhook(monkeypatch, pending, key="hook-secret", code="BH-0001")
    assert resp.status_code == 400
    resp, _ = await _post_webhook(monkeypatch, pending, key="hook-secret")
    assert resp.status_code == 409
    missing = _WebhookSession(None, shown_in=[], products=[], orders=[])
    resp, _ = await _post_webhook(monkeypatch, missing, key="hook-secret")
    assert resp.status_code == 404
    assert pending.added == []


async def test_approval_webhook_disabled_without_key(monkeypatch):
    import httpx
    from pydantic import SecretStr

    from app.config import settings
    from app.main import app

    monkeypatch.setattr(settings, "approval_webhook_api_key", SecretStr(""))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            "/api/webhooks/approval-decided", json={"code": "AP-0001"},
            headers={"Authorization": "Apikey anything"},
        )
    assert resp.status_code == 503


def test_excess_transfer_notice_preserves_delivered_order():
    ticket = _ticket(
        status="approved", order_code="DH-0009",
        payload={"approval_kind": "receipt_review", "excess_transfer": True},
    )
    order = SimpleNamespace(
        order_code="DH-0009", payment_status="paid", order_status="delivered",
        payment_method="vietqr", installment_months=None, subtotal=1_000_000,
        total=1_000_000, discount=0, items=[],
    )
    message, artifacts = compose_decision_message(ticket, order=order)
    assert "khoản chuyển" in message
    assert "đóng gói" not in message and "đã hoàn tiền" not in message
    assert artifacts[1]["order_status"] == "delivered"


async def test_owner_decision_notifies_customer_and_survives_notify_failure(monkeypatch):
    import httpx
    from pydantic import SecretStr

    from app.config import settings
    from app.main import app
    from tests.test_approvals import _approval_client, _FakeApprovalSession, _make_approval_ticket

    monkeypatch.setattr(settings, "owner_password", SecretStr("test-owner-password"))
    t1 = _make_approval_ticket(1, "AP-0001", "refund_exception", "DH-0001")
    t2 = _make_approval_ticket(2, "AP-0002", "refund_exception", "DH-0001")
    order = SimpleNamespace(order_code="DH-0001", payment_status="paid", order_status="delivered",
                            items=[])
    session = _FakeApprovalSession(tickets=[t1, t2], orders=[order])
    monkeypatch.setattr("app.api.approvals.SessionLocal", lambda: session)
    synced: list[Any] = []

    async def _fake_sync(notices: list[DecisionNotice]) -> None:
        synced.extend(notices)

    async def _fake_stage(_session: Any, ticket: Ticket) -> list[DecisionNotice]:
        if ticket.code == "AP-0002":
            raise RuntimeError("notify broke")
        return [DecisionNotice("chat-a", "x"), DecisionNotice("chat-b", "x")]

    monkeypatch.setattr("app.api.approvals.sync_agent_memory", _fake_sync)
    monkeypatch.setattr("app.api.approvals.stage_decision_notices", _fake_stage)
    async with _approval_client(httpx.ASGITransport(app=app)) as client:
        ok = await client.post("/api/approvals/AP-0001/reject", json={})
        broken = await client.post("/api/approvals/AP-0002/reject", json={})

    assert ok.status_code == 200 and ok.json()["customer_notified_sessions"] == 2
    assert [n.session_id for n in synced] == ["chat-a", "chat-b"]
    assert broken.status_code == 200 and broken.json()["customer_notified_sessions"] == 0
    assert t2.status == "rejected"
