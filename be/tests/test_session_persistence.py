from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver

from app.agent import checkpoint as checkpoint_module
from app.agent.graph import build_graph
from app.agent.llm import MockLLM
from app.config import settings
from app.db import get_session
from app.main import app
from app.models import ChatMessage, ChatSession, Customer, Order, Ticket
from app.services.session_store import load_session_history, persist_chat_turn_in_session


class _FakeScalars:
    def __init__(self, values: list[Any]) -> None:
        self._values = values

    def first(self) -> Any:
        return self._values[0] if self._values else None

    def all(self) -> list[Any]:
        return list(self._values)


class _FakeResult:
    def __init__(self, values: list[Any]) -> None:
        self._values = values

    def scalars(self) -> _FakeScalars:
        return _FakeScalars(self._values)

    def all(self) -> list[Any]:
        return list(self._values)


class _FakeTx:
    async def __aenter__(self) -> "_FakeTx":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False


class FakeChatAsyncSession:
    """In-memory async session double for ChatSession/ChatMessage persistence tests."""

    def __init__(self, customer_ids: list[int] | None = None) -> None:
        self.sessions: dict[str, ChatSession] = {}
        self.messages: list[ChatMessage] = []
        self.orders: dict[str, Order] = {}
        self.tickets: dict[str, Ticket] = {}
        self.customer_ids: set[int] = set(customer_ids or [])
        self._next_msg_id = 1

    def begin(self) -> _FakeTx:
        return _FakeTx()

    def add(self, obj: Any) -> None:
        now = datetime.now(UTC)
        if isinstance(obj, ChatSession):
            if obj.created_at is None:
                obj.created_at = now
            if obj.updated_at is None:
                obj.updated_at = now
            self.sessions[obj.id] = obj
        elif isinstance(obj, ChatMessage):
            if obj.id is None:
                obj.id = self._next_msg_id
                self._next_msg_id += 1
            if obj.created_at is None:
                obj.created_at = now
            self.messages.append(obj)

    async def flush(self) -> None:
        return None

    async def execute(self, stmt: Any) -> _FakeResult:
        compiled = stmt.compile()
        params = compiled.params
        sql = str(compiled)

        if "FROM customers" in sql:
            target_id = next((v for k, v in params.items() if k.startswith("id_")), None)
            if target_id in self.customer_ids:
                return _FakeResult([target_id])
            return _FakeResult([])

        if "FROM chat_sessions" in sql:
            sid = next((v for k, v in params.items() if k.startswith("id_")), None)
            found = self.sessions.get(sid) if isinstance(sid, str) else None
            return _FakeResult([found] if found is not None else [])

        if "FROM chat_messages" in sql:
            sid = next((v for k, v in params.items() if k.startswith("session_id_")), None)
            matched = [m for m in self.messages if m.session_id == sid]
            matched.sort(key=lambda m: m.id or 0)
            return _FakeResult(matched)

        if "FROM orders" in sql:
            codes = params.get("order_code_1", [])
            return _FakeResult([self.orders[code] for code in codes if code in self.orders])

        if "FROM tickets" in sql:
            codes = params.get("code_1", [])
            return _FakeResult([self.tickets[code] for code in codes if code in self.tickets])

        return _FakeResult([])


@pytest.mark.parametrize("qr_type", ["qr", "vietqr"])
async def test_history_refreshes_qr_amount_and_order_discount_after_approval(qr_type, monkeypatch):
    monkeypatch.setattr(settings, "shop_account_no", "1234")
    monkeypatch.setattr(settings, "shop_account_name", "TEST SHOP")
    db = FakeChatAsyncSession()
    order_code = "DH-0012"
    original_url = (
        "https://img.vietqr.io/image/970422-1234-compact2.png"
        "?amount=1780000&addInfo=DH-0012&accountName=TEST%20SHOP"
    )
    await persist_chat_turn_in_session(
        db,
        session_id="sess-discount",
        turn_id="turn-discount",
        user_text="Xác nhận",
        assistant_text="Đã tạo đơn.",
        latency_ms=4,
        tool_calls=[],
        guardrail=None,
        artifacts=[
            {"type": "order", "order_code": order_code, "total": 1_780_000, "discount": 0},
            {"type": qr_type, "order_code": order_code, "amount": 1_780_000, "url": original_url},
        ],
    )
    db.orders[order_code] = Order(
        order_code=order_code,
        order_status="created",
        payment_status="pending",
        subtotal=1_780_000,
        total=1_477_400,
        discount=302_600,
    )

    history = await load_session_history(db, "sess-discount")
    order, qr = history["messages"][1]["artifacts"]
    assert qr["amount"] == 1_477_400
    assert urlsplit(qr["url"]).path == "/image/970422-1234-compact2.png"
    assert parse_qs(urlsplit(qr["url"]).query) == {
        "amount": ["1477400"],
        "addInfo": [order_code],
        "accountName": ["TEST SHOP"],
    }
    assert order["total"] == 1_477_400
    assert order["discount"] == 302_600
    assert db.messages[1].trace["artifacts"][1]["url"] == original_url


@pytest.mark.parametrize(
    ("decision", "method", "payment_status", "verified", "existing_qr", "expects_qr"),
    [
        ("approved", "vietqr", "pending", True, False, True),
        ("approved", "vietqr", "pending", True, True, True),
        ("approved", "vietqr", "pending", False, False, False),
        ("rejected", "vietqr", "pending", True, False, False),
        ("pending", "vietqr", "pending", True, False, False),
        ("approved", "cod", "pending", True, False, False),
        ("approved", "vietqr", "paid", True, False, False),
        ("approved", "vietqr", "cancelled", True, False, False),
        ("approved", "vietqr", "unlinked", True, False, False),
    ],
)
async def test_history_delivers_owner_decision_and_eligible_missing_qr(
    decision, method, payment_status, verified, existing_qr, expects_qr, monkeypatch,
):
    monkeypatch.setattr(settings, "shop_account_no", "1234")
    monkeypatch.setattr(settings, "shop_account_name", "TEST SHOP")
    db = FakeChatAsyncSession()
    order_code, code = "DH-0012", "AP-0003"
    artifacts = []
    if verified:
        artifacts.append({"type": "order", "order_code": order_code, "items_warranty": []})
    if existing_qr:
        artifacts.append({
            "type": "qr", "order_code": order_code, "amount": 1_780_000,
            "url": "https://img.vietqr.io/image/970422-1234-compact2.png?amount=1780000"
                   "&addInfo=DH-0012&accountName=TEST%20SHOP",
        })
    linked_order_code = None if payment_status == "unlinked" else order_code
    artifacts.append({"type": "approval", "code": code, "order_code": linked_order_code,
                      "status": "pending", "approval_kind": "b2b_discount"})
    await persist_chat_turn_in_session(
        db, session_id="approval-chat", turn_id="approval-turn", user_text="Xin giảm giá",
        assistant_text="Đang chờ chủ shop duyệt", latency_ms=4, tool_calls=[], guardrail=None,
        artifacts=artifacts,
    )
    db.orders[order_code] = Order(
        order_code=order_code,
        order_status="cancelled" if payment_status == "cancelled" else "created",
        payment_status="paid" if payment_status == "paid" else "pending",
        payment_method=method, total=1_477_400, discount=302_600,
    )
    db.tickets[code] = Ticket(
        code=code, kind="approval", order_code=linked_order_code, status=decision,
        payload={"approval_kind": "b2b_discount", "approved_discount_pct": 17,
                 "reviewer_note": "internal-only"},
    )

    history = await load_session_history(db, "approval-chat")
    updated = history["messages"][1]["artifacts"]
    approval = next(art for art in updated if art["type"] == "approval")
    assert approval["status"] == decision
    assert bool(approval.get("customer_message")) is (decision != "pending")
    assert "internal-only" not in str(approval)
    if decision == "approved":
        assert approval["approved_discount_pct"] == 17
    generated = [art for art in updated if art.get("approval_code") == code]
    assert len(generated) == int(expects_qr)
    if generated:
        qr = generated[0]
        assert qr["type"] == "qr"
        assert qr["amount"] == 1_477_400
        query = parse_qs(urlsplit(qr["url"]).query)
        assert query["addInfo"] == [order_code]
        assert query["amount"] == ["1477400"]
        assert sum(art["type"] == "qr" for art in updated) == 1
        if existing_qr:
            assert query["accountName"] == ["TEST SHOP"]
    assert db.messages[1].trace["artifacts"] == artifacts


@pytest.mark.parametrize("original_url", ["", "https://img.vietqr.io/image/970422-0000-compact2.png"])
async def test_pending_checkout_recovers_after_shop_configures_payment(original_url, monkeypatch):
    monkeypatch.setattr(settings, "shop_account_no", "0000")
    monkeypatch.setattr(settings, "shop_account_name", "TEST SHOP")
    db = FakeChatAsyncSession()
    code = "DH-0012"
    await persist_chat_turn_in_session(
        db, session_id="payment-setup", turn_id="t-1", user_text="Xác nhận",
        assistant_text="Quét mã QR để chuyển khoản.", latency_ms=4, guardrail=None,
        tool_calls=[{"name": "create_order_with_qr", "ok": True}],
        artifacts=[{"type": "qr", "order_code": code, "amount": 1_450_000, "url": original_url}],
    )
    db.orders[code] = Order(
        order_code=code, order_status="created", payment_status="pending", payment_method="vietqr",
        total=1_203_500, discount=246_500,
    )

    waiting = (await load_session_history(db, "payment-setup"))["messages"][1]
    assert "Vui lòng chờ" in waiting["text"]
    assert waiting["artifacts"][0]["url"] == ""
    assert "account_no" not in waiting["artifacts"][0]

    monkeypatch.setattr(settings, "shop_account_no", "123456789")
    ready = (await load_session_history(db, "payment-setup"))["messages"][1]
    assert "quét mã VietQR" in ready["text"]
    assert ready["artifacts"][0]["account_no"] == "123456789"
    assert "amount=1203500" in ready["artifacts"][0]["url"]
    assert db.messages[1].trace["artifacts"][0]["url"] == original_url


async def test_proactive_discount_notice_recovers_when_payment_is_configured(monkeypatch):
    from app.services.vietqr import TRANSFER_UNAVAILABLE

    monkeypatch.setattr(settings, "shop_account_no", "1234")
    monkeypatch.setattr(settings, "shop_account_name", "TEST SHOP")
    db = FakeChatAsyncSession()
    code, order_code = "AP-0003", "DH-0012"
    await persist_chat_turn_in_session(
        db, session_id="payment-approval", turn_id="t-1", user_text="Xin giảm giá",
        assistant_text=TRANSFER_UNAVAILABLE, latency_ms=4, guardrail=None, tool_calls=[],
        artifacts=[
            {"type": "approval", "code": code, "order_code": order_code, "status": "approved"},
            {"type": "qr", "order_code": order_code, "amount": 1_203_500, "url": ""},
        ],
    )
    db.messages[1].trace["proactive"] = True
    db.orders[order_code] = Order(
        order_code=order_code, order_status="created", payment_status="pending",
        payment_method="vietqr", total=1_203_500, discount=246_500,
    )
    db.tickets[code] = Ticket(
        code=code, kind="approval", order_code=order_code, status="approved",
        payload={"approval_kind": "b2b_discount", "approved_discount_pct": 17},
    )

    notice = (await load_session_history(db, "payment-approval"))["messages"][1]
    assert "17%" in notice["text"] and "thanh toán qua VietQR" in notice["text"]
    assert TRANSFER_UNAVAILABLE not in notice["text"]
    assert "amount=1203500" in notice["artifacts"][1]["url"]


@pytest.mark.parametrize(
    ("raw_url", "expected"),
    [
        ("postgresql+asyncpg://app:app@db:5432/sales", "postgresql://app:app@db:5432/sales"),
        (
            "postgresql+psycopg://app:app@localhost:5433/sales",
            "postgresql://app:app@localhost:5433/sales",
        ),
        (
            "postgres://app:app@host:5432/sales?sslmode=require",
            "postgresql://app:app@host:5432/sales?sslmode=require",
        ),
        ("postgresql://app:app@db:5432/sales", "postgresql://app:app@db:5432/sales"),
        ("sqlite+aiosqlite:///test.db", ""),
        ("", ""),
        ("   ", ""),
    ],
)
def test_normalize_psycopg_conninfo(raw_url: str, expected: str):
    assert checkpoint_module.normalize_psycopg_conninfo(raw_url) == expected


async def test_init_checkpointer_fallbacks_cleanly_to_memory_saver(
    monkeypatch: pytest.MonkeyPatch,
):
    await checkpoint_module.close_checkpointer()

    cp_empty = await checkpoint_module.init_checkpointer("sqlite+aiosqlite:///local.db")
    assert isinstance(cp_empty, MemorySaver)
    assert isinstance(checkpoint_module.get_checkpointer(), MemorySaver)

    monkeypatch.setattr(checkpoint_module.sys, "platform", "linux")

    def _fail_deps():
        raise RuntimeError("DB unreachable")

    monkeypatch.setattr(checkpoint_module, "_load_postgres_deps", _fail_deps)
    cp_fallback = await checkpoint_module.init_checkpointer(
        "postgresql+asyncpg://app:app@db:5432/sales"
    )
    assert isinstance(cp_fallback, MemorySaver)
    assert isinstance(checkpoint_module.get_checkpointer(), MemorySaver)


async def test_init_checkpointer_wires_async_postgres_saver_and_close(
    monkeypatch: pytest.MonkeyPatch,
):
    created_pools: list[Any] = []
    setup_calls: list[str] = []
    sentinel_dict_row = object()

    class _FakePool:
        def __init__(self, *, conninfo: str, min_size: int, max_size: int, open: bool, kwargs: Any):
            self.conninfo = conninfo
            self.min_size = min_size
            self.max_size = max_size
            self.open_on_init = open
            self.kwargs = kwargs
            self.opened_with: tuple[bool, float] | None = None
            self.closed = False
            created_pools.append(self)

        async def open(self, *, wait: bool = True, timeout: float = 30.0) -> None:
            self.opened_with = (wait, timeout)

        async def close(self) -> None:
            self.closed = True

    class _FakeSaver:
        def __init__(self, pool: _FakePool) -> None:
            self.pool = pool

        async def setup(self) -> None:
            setup_calls.append("setup")

    monkeypatch.setattr(checkpoint_module.sys, "platform", "linux")
    monkeypatch.setattr(
        checkpoint_module,
        "_load_postgres_deps",
        lambda: (sentinel_dict_row, _FakePool, _FakeSaver),
    )

    saver = await checkpoint_module.init_checkpointer("postgresql+asyncpg://app:app@db:5432/sales")
    assert isinstance(saver, _FakeSaver)
    assert checkpoint_module.get_checkpointer() is saver
    assert len(created_pools) == 1
    pool = created_pools[0]
    assert pool.conninfo == "postgresql://app:app@db:5432/sales"
    assert pool.min_size == 1
    assert pool.max_size == 10
    assert pool.open_on_init is False
    assert pool.kwargs == {
        "autocommit": True,
        "prepare_threshold": 0,
        "row_factory": sentinel_dict_row,
    }
    assert pool.opened_with == (True, 5.0)
    assert setup_calls == ["setup"]

    await checkpoint_module.close_checkpointer()
    assert pool.closed is True
    assert isinstance(checkpoint_module.get_checkpointer(), MemorySaver)


async def test_multi_turn_mock_agent_memory_with_same_thread_id():
    @tool
    async def search_products(query: str) -> dict[str, Any]:
        """Stub catalog search."""
        item = {
            "sku": "KB-001",
            "name": "Bàn phím cơ KeyFlow K2 Pro",
            "price": 1_890_000,
            "stock": 18,
            "image_url": "/products/KB-001.webp",
            "related": [],
        }
        return {
            "ok": True,
            "items": [item],
            "artifact": {"type": "products", "items": [item]},
        }

    graph = build_graph(
        llm=MockLLM(),
        tools_by_name={"search_products": search_products},
    )
    config = {"configurable": {"thread_id": "sess-multi-1"}, "recursion_limit": 25}

    res1 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="tư vấn bàn phím cơ")],
            "turn_id": "turn-1",
            "guard_retries": 0,
        },
        config=config,
    )
    res2 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="xem thêm mẫu khác")],
            "turn_id": "turn-2",
            "guard_retries": 0,
        },
        config=config,
    )
    assert len(res2["messages"]) > len(res1["messages"])
    human_texts = [m.content for m in res2["messages"] if isinstance(m, HumanMessage)]
    assert "tư vấn bàn phím cơ" in human_texts
    assert "xem thêm mẫu khác" in human_texts


async def test_persist_chat_turn_and_reload_endpoint():
    fake_session = FakeChatAsyncSession(customer_ids=[7])
    _ = Customer  # ensure model reference stays valid for schema compatibility tests

    await persist_chat_turn_in_session(
        fake_session,  # type: ignore[arg-type]
        session_id="sess-reload-1",
        turn_id="turn-a",
        user_text="tư vấn bàn phím cho mac",
        assistant_text="Dạ em gợi ý mẫu KB-001 ạ.",
        latency_ms=345,
        tool_calls=[
            {
                "name": "search_products",
                "args": {"query": "mac"},
                "ok": True,
                "summary": "Tìm thấy 1 kết quả",
                "duration_ms": 120,
            }
        ],
        guardrail={"passed": True, "violations": [], "retried": False},
        artifacts=[{"type": "products", "items": []}],
        stage="LEAD",
        slots={"os_hint": "macOS"},
        customer_id=999,  # non-existent customer_id must be ignored safely
    )

    await persist_chat_turn_in_session(
        fake_session,  # type: ignore[arg-type]
        session_id="sess-reload-1",
        turn_id="turn-b",
        user_text="báo giá 2 cái KB-001",
        assistant_text="Dạ tổng 3.780.000đ ạ.",
        latency_ms=210,
        tool_calls=[],
        guardrail={"passed": True, "violations": [], "retried": False},
        artifacts=[],
        stage="SALE",
        slots={"budget_vnd": 4_000_000},
        customer_id=7,
    )

    stored_session = fake_session.sessions["sess-reload-1"]
    assert stored_session.stage == "SALE"
    assert stored_session.slots == {"os_hint": "macOS", "budget_vnd": 4_000_000}
    assert stored_session.customer_id == 7
    assert len(fake_session.messages) == 4

    async def _override_get_session():
        yield fake_session

    app.dependency_overrides[get_session] = _override_get_session
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            missing_resp = await client.get("/api/chat/sessions/not-created-yet")
            assert missing_resp.status_code == 200
            missing_data = missing_resp.json()
            assert missing_data == {
                "session_id": "not-created-yet",
                "exists": False,
                "stage": "consult",
                "slots": {},
                "messages": [],
            }

            hit_resp = await client.get("/api/chat/sessions/sess-reload-1")
            assert hit_resp.status_code == 200
            hit_data = hit_resp.json()
            assert hit_data["exists"] is True
            assert hit_data["stage"] == "SALE"
            assert hit_data["slots"] == {"os_hint": "macOS", "budget_vnd": 4_000_000}
            assert len(hit_data["messages"]) == 4
            assert hit_data["messages"][0]["role"] == "user"
            assert hit_data["messages"][0]["text"] == "tư vấn bàn phím cho mac"
            assert hit_data["messages"][1]["role"] == "assistant"
            assert hit_data["messages"][1]["latency_ms"] == 345
            assert hit_data["messages"][1]["tools"] == [
                {"name": "search_products", "status": "done", "summary": "Tìm thấy 1 kết quả"}
            ]
            assert hit_data["messages"][1]["guardrail"] == {
                "passed": True,
                "violations": [],
                "retried": False,
            }
            assert hit_data["messages"][1]["artifacts"] == [{"type": "products", "items": []}]
    finally:
        app.dependency_overrides.clear()


async def test_stream_chat_persists_turn_and_ignores_db_failure(monkeypatch: pytest.MonkeyPatch):
    saved_calls: list[dict[str, Any]] = []

    class _FakeGraph:
        async def astream(self, turn_input: Any, config: Any, stream_mode: str = "updates"):
            yield {
                "agent": {
                    "messages": [
                        AIMessage(
                            content="",
                            tool_calls=[
                                {
                                    "name": "search_products",
                                    "args": {"query": "ban phim"},
                                    "id": "call-1",
                                }
                            ],
                        )
                    ]
                }
            }
            yield {
                "tools": {
                    "tool_records": [
                        {
                            "name": "search_products",
                            "ok": True,
                            "output": {
                                "ok": True,
                                "items": [{"sku": "KB-001"}],
                                "artifact": {"type": "products", "items": []},
                            },
                        }
                    ]
                }
            }
            yield {"agent": {"messages": [AIMessage(content="[MOCK] Tìm thấy KB-001")]}}
            yield {
                "guardrail": {
                    "messages": [],
                    "guard_result": {
                        "passed": True,
                        "violations": [],
                        "retried": False,
                        "final": True,
                    },
                }
            }

    async def _fake_save_chat_turn(**kwargs: Any) -> None:
        saved_calls.append(kwargs)

    monkeypatch.setattr("app.api.chat.get_graph", lambda: _FakeGraph())
    monkeypatch.setattr("app.api.chat.save_chat_turn", _fake_save_chat_turn)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/chat/stream",
            json={"session_id": "sess-sse-1", "message": "tìm bàn phím"},
        )
        assert resp.status_code == 200
        assert "event: message" in resp.text
        assert "event: done" in resp.text
        assert "event: error" not in resp.text

    assert len(saved_calls) == 1
    recorded = saved_calls[0]
    assert recorded["session_id"] == "sess-sse-1"
    assert recorded["user_text"] == "tìm bàn phím"
    assert recorded["assistant_text"] == "[MOCK] Tìm thấy KB-001"
    assert recorded["latency_ms"] >= 0
    assert len(recorded["tool_calls"]) == 1
    assert recorded["tool_calls"][0]["name"] == "search_products"
    assert recorded["tool_calls"][0]["ok"] is True
    assert recorded["artifacts"] == [{"type": "products", "items": []}]

    async def _broken_save_chat_turn(**kwargs: Any) -> None:
        raise RuntimeError("DB down")

    monkeypatch.setattr("app.api.chat.save_chat_turn", _broken_save_chat_turn)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp2 = await client.post(
            "/api/chat/stream",
            json={"session_id": "sess-sse-2", "message": "tìm bàn phím"},
        )
        assert resp2.status_code == 200
        assert "event: message" in resp2.text
        assert "event: done" in resp2.text
        assert "event: error" not in resp2.text


async def test_proactive_discount_notice_keeps_order_and_totals_in_demo_mode(monkeypatch):
    from app.services.vietqr import DEMO_TRANSFER_NOTICE

    monkeypatch.setattr(settings, "shop_account_no", "0000000000")
    monkeypatch.setattr(settings, "allow_demo_vietqr", True)
    db = FakeChatAsyncSession()
    code, order_code = "AP-0006", "DH-0010"
    await persist_chat_turn_in_session(
        db, session_id="payment-demo-s2", turn_id="t-1", user_text="Xin giảm 17% đơn DH-0010",
        assistant_text="Dạ em báo tin vui...", latency_ms=4, guardrail=None, tool_calls=[],
        artifacts=[{"type": "approval", "code": code, "order_code": None, "status": "approved"}],
    )
    db.messages[1].trace["proactive"] = True
    db.orders[order_code] = Order(
        order_code=order_code, order_status="created", payment_status="pending",
        payment_method="vietqr", total=1_203_500, discount=246_500,
    )
    db.tickets[code] = Ticket(
        code=code, kind="approval", order_code=order_code, status="approved",
        payload={
            "approval_kind": "b2b_discount",
            "approved_discount_pct": 17,
            "chat_session_id": "payment-demo-s2",
        },
    )

    notice = (await load_session_history(db, "payment-demo-s2"))["messages"][1]
    assert "DH-0010" in notice["text"]
    assert "AP-0006" in notice["text"]
    assert "1.203.500₫" in notice["text"]
    assert "246.500₫" in notice["text"]
    assert DEMO_TRANSFER_NOTICE in notice["text"]
    assert any(a["type"] == "qr" and a["order_code"] == "DH-0010" for a in notice["artifacts"])


async def test_sse_error_after_create_order_recovers_and_persists(monkeypatch):
    import httpx

    from app.main import app

    saved_calls: list[dict[str, Any]] = []

    class _FailAfterOrderGraph:
        async def astream(self, *_args: Any, **_kwargs: Any):
            yield {
                "tools": {
                    "tool_records": [
                        {
                            "name": "create_order_with_qr",
                            "ok": True,
                            "output": {
                                "ok": True,
                                "order_code": "DH-0099",
                                "order_status": "created",
                                "payment_status": "pending",
                                "payment_method": "vietqr",
                                "total": 1_890_000,
                                "artifact": {
                                    "type": "qr",
                                    "order_code": "DH-0099",
                                    "amount": 1_890_000,
                                    "url": "https://img.vietqr.io/image/x.png?amount=1890000",
                                },
                            },
                        }
                    ]
                }
            }
            raise RuntimeError("LLM timeout after commit")

    async def _fake_save(**kwargs: Any) -> None:
        saved_calls.append(kwargs)

    monkeypatch.setattr("app.api.chat.get_graph", lambda: _FailAfterOrderGraph())
    monkeypatch.setattr("app.api.chat.save_chat_turn", _fake_save)
    monkeypatch.setattr(
        "app.api.chat.resolve_logged_in_claims",
        lambda *_a: _async_tuple((None, None)),
    )
    monkeypatch.setattr(
        "app.api.chat.get_session_account_owner",
        lambda *_a: _async_tuple((None, False)),
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/chat/stream",
            json={"session_id": "sess-order-err", "message": "OK chốt đơn"},
        )
    assert resp.status_code == 200
    assert "event: message" in resp.text
    assert "DH-0099" in resp.text
    assert "event: error" not in resp.text
    assert len(saved_calls) == 1
    assert any(a.get("order_code") == "DH-0099" for a in saved_calls[0]["artifacts"])


async def _async_tuple(val: Any) -> Any:
    return val

