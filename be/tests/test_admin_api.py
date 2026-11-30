"""Kiểm thử offline cho Bàn điều hành Chủ shop (/api/admin/*) & khóa phân quyền Owner."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.api import admin as admin_api
from app.config import Settings, settings
from app.db import get_session
from app.main import app
from app.models import (
    ChatMessage,
    ChatSession,
    Customer,
    KBEdge,
    Order,
    PaymentReceipt,
    Product,
    Ticket,
)
from app.services import auth_core
from app.services.owner_auth import issue_owner_token, read_owner_token

TEST_SECRET = b"owner-admin-test-secret"


@pytest.fixture(autouse=True)
def _patch_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth_core, "_secret", lambda: TEST_SECRET)
    app.state.demo_rate_limiter.buckets.clear()


class _FakeScalarResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def first(self) -> Any:
        return self._rows[0] if self._rows else None

    def all(self) -> list[Any]:
        return self._rows


class _FakeResult:
    def __init__(self, rows: list[Any], *, scalar_val: Any = None) -> None:
        self._rows = rows
        self._scalar_val = scalar_val

    def scalars(self) -> _FakeScalarResult:
        return _FakeScalarResult(self._rows)

    def scalar_one(self) -> Any:
        return self._scalar_val

    def all(self) -> list[Any]:
        return self._rows


class _BeginCtx:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *exc: object) -> bool:
        return False


class _FakeAdminDB:
    """Fake AsyncSession nhẹ để kiểm thử toàn bộ route /api/admin/* không cần Postgres."""

    def __init__(self) -> None:
        now = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)
        self.customers = [
            Customer(
                id=1,
                name="Công ty NovaTech",
                phone="0902000222",
                email="ketoan@novatech.example",
                customer_type="b2b",
                profile={"company": "NovaTech", "tax_id": "0312345678"},
                password_hash=None,
                created_at=now,
            ),
            Customer(
                id=2,
                name="Nguyễn Minh Anh",
                phone="0901000111",
                email="minhanh@example.com",
                customer_type="retail",
                profile={"device": "MacBook Air M2"},
                password_hash=None,
                created_at=now,
            ),
        ]
        self.products = [
            Product(
                sku="CHG-002",
                name="Củ sạc GaN 100W v1",
                category="Sạc & Nguồn",
                brand="VoltMax",
                price=1_190_000,
                stock=0,
                warranty_months=12,
                description="Hết hàng",
                specs={},
            ),
            Product(
                sku="CHG-003",
                name="Củ sạc GaN 100W Gen2",
                category="Sạc & Nguồn",
                brand="VoltMax",
                price=1_290_000,
                stock=14,
                warranty_months=18,
                description="Bản mới",
                specs={},
            ),
            Product(
                sku="KB-001",
                name="Bàn phím KeyFlow K2 Pro",
                category="Bàn phím cơ",
                brand="KeyFlow",
                price=1_890_000,
                stock=3,
                warranty_months=12,
                description="Low stock",
                specs={},
            ),
        ]
        self.edges = [
            KBEdge(
                id=1,
                src_type="product",
                src_id="CHG-003",
                rel="REPLACES",
                dst_type="product",
                dst_id="CHG-002",
            )
        ]
        self.orders = [
            Order(
                id=1,
                order_code="DH-0001",
                customer_id=2,
                items=[
                    {
                        "sku": "KB-001",
                        "name": "KeyFlow K2 Pro",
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
                shipping_address="12 Lê Lợi, Q1",
                created_at=now,
            ),
            Order(
                id=2,
                order_code="DH-0002",
                customer_id=1,
                items=[
                    {
                        "sku": "KB-001",
                        "name": "KeyFlow K2 Pro",
                        "qty": 15,
                        "unit_price": 1_890_000,
                        "line_total": 28_350_000,
                    }
                ],
                subtotal=28_350_000,
                discount=0,
                total=28_350_000,
                payment_method="vietqr",
                installment_months=None,
                payment_status="pending",
                order_status="created",
                shipping_address="100 Nguyễn Thị Minh Khai, Q3",
                created_at=now,
            ),
            Order(
                id=3,
                order_code="DH-0005",
                customer_id=2,
                items=[
                    {
                        "sku": "CHG-003",
                        "name": "Củ sạc GaN 100W Gen2",
                        "qty": 1,
                        "unit_price": 1_290_000,
                        "line_total": 1_290_000,
                    }
                ],
                subtotal=1_290_000,
                discount=0,
                total=1_290_000,
                payment_method="vietqr",
                installment_months=None,
                payment_status="review_required",
                order_status="created",
                shipping_address="12 Lê Lợi, Q1",
                created_at=now,
            ),
        ]
        self.receipts = [
            PaymentReceipt(
                id=1,
                order_code="DH-0001",
                tx_ref="FT263280001001",
                amount=1_890_000,
                content="DH-0001",
                risk_status="valid",
                risk_reason="",
                created_at=now,
            )
        ]
        self.tickets = [
            Ticket(
                id=1,
                code="BH-0001",
                kind="warranty",
                order_code="DH-0001",
                status="open",
                priority="normal",
                summary="Chập chờn Bluetooth sau sleep",
                payload={"sku": "KB-001", "customer_phone": "0901000111"},
                comments=[{"text": "Đã thử reset Fn+J+Z", "created_at": now.isoformat()}],
                created_at=now,
            ),
            Ticket(
                id=2,
                code="AP-0001",
                kind="approval",
                order_code="DH-0002",
                status="open",
                priority="normal",
                summary="Công ty NovaTech mua 15 bộ xin giảm 15%",
                payload={"approval_kind": "b2b_discount", "requested_discount_pct": 15},
                comments=[],
                created_at=now,
            ),
            Ticket(
                id=3,
                code="AP-0002",
                kind="approval",
                order_code="DH-0005",
                status="pending",
                priority="high",
                summary="Cảnh báo trùng tx_ref FT263280001001",
                payload={
                    "approval_kind": "receipt_review",
                    "receipt_risk": "duplicate_tx_ref",
                    "tx_ref": "FT263280001001",
                    "image_ref": "sample:bill_duplicate_txref.png",
                    "risk_reason": "Mã giao dịch đã dùng ở đơn DH-0001.",
                    "extracted": {
                        "tx_ref": "FT263280001001",
                        "amount": 1_290_000,
                        "memo": "DH-0005",
                    },
                },
                comments=[],
                created_at=now,
            ),
        ]
        self.sessions = [
            ChatSession(
                id="sess-demo-1",
                customer_id=2,
                stage="sale",
                cart=[],
                slots={"device": "MacBook Air M2"},
                created_at=now,
                updated_at=now,
            )
        ]
        self.messages = [
            ChatMessage(
                id=1,
                session_id="sess-demo-1",
                role="user",
                content="Kiểm tra bill DH-0005 giúp mình",
                trace={"turn_id": "t1", "image_ref": "sample:bill_duplicate_txref.png"},
                created_at=now,
            ),
            ChatMessage(
                id=2,
                session_id="sess-demo-1",
                role="assistant",
                content="Dạ em đã chuyển sang Chủ shop rà soát ạ.",
                trace={
                    "turn_id": "t1",
                    "latency_ms": 420,
                    "tools": [
                        {
                            "name": "verify_payment_receipt",
                            "status": "done",
                            "summary": "Chờ duyệt AP-0002",
                        }
                    ],
                    "guardrail": {"passed": True, "violations": [], "retried": True},
                    "artifacts": [],
                },
                created_at=now,
            ),
        ]

    def begin(self) -> _BeginCtx:
        return _BeginCtx()

    def begin_nested(self) -> _BeginCtx:
        return _BeginCtx()

    async def refresh(self, obj: object) -> None:
        return None

    async def flush(self) -> None:
        return None

    async def execute(self, stmt: Any) -> _FakeResult:
        sql = str(stmt)
        compiled = str(stmt.compile(compile_kwargs={"literal_binds": True}))
        if "count(" in sql.lower() and "FROM chat_sessions" in sql:
            return _FakeResult([], scalar_val=len(self.sessions))
        if "count(" in sql.lower() and "FROM tickets" in sql:
            if "'warranty'" in compiled:
                w = [t for t in self.tickets if t.kind == "warranty"]
                return _FakeResult([], scalar_val=len(w))
            ap = [t for t in self.tickets if t.kind == "approval"]
            return _FakeResult([], scalar_val=len(ap))
        if "FROM chat_sessions" in sql and "JOIN customers" in sql:
            cust_map = {c.id: c for c in self.customers}
            return _FakeResult([(s, cust_map.get(s.customer_id)) for s in self.sessions])
        if "FROM orders" in sql and "JOIN customers" in sql:
            cust_map = {c.id: c for c in self.customers}
            return _FakeResult([(o, cust_map.get(o.customer_id)) for o in reversed(self.orders)])
        if "FROM tickets" in sql:
            if "'warranty'" in compiled:
                if "'BH-0001'" in compiled:
                    return _FakeResult([t for t in self.tickets if t.code == "BH-0001"])
                return _FakeResult([t for t in self.tickets if t.kind == "warranty"])
            if "'approval'" in compiled:
                ap = [t for t in self.tickets if t.kind == "approval"]
                if "'AP-0001'" in compiled:
                    return _FakeResult([t for t in ap if t.code == "AP-0001"])
                return _FakeResult(list(reversed(ap)))
            return _FakeResult(self.tickets)
        if "FROM orders" in sql:
            if "orders.order_code = 'DH-0002'" in compiled:
                return _FakeResult([o for o in self.orders if o.order_code == "DH-0002"])
            return _FakeResult(self.orders)
        if "FROM products" in sql:
            return _FakeResult(sorted(self.products, key=lambda p: (p.stock, p.sku)))
        if "FROM kb_edges" in sql:
            return _FakeResult(self.edges)
        if "FROM customers" in sql:
            return _FakeResult(self.customers)
        if "FROM payment_receipts" in sql:
            return _FakeResult(self.receipts)
        if "FROM chat_messages" in sql:
            if "role = 'assistant'" in str(stmt.compile(compile_kwargs={"literal_binds": True})):
                return _FakeResult([m for m in self.messages if m.role == "assistant"])
            return _FakeResult(self.messages)
        return _FakeResult([])


async def _call(db: _FakeAdminDB, method: str, path: str, **kwargs: Any) -> httpx.Response:
    async def _override() -> Any:
        yield db

    app.dependency_overrides[get_session] = _override
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, path, **kwargs)
    finally:
        app.dependency_overrides.pop(get_session, None)


async def test_owner_auth_separates_customer_and_owner_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = _FakeAdminDB()
    monkeypatch.setattr(settings, "owner_password", SecretStr("owner-secret-999"))
    monkeypatch.setattr(settings, "allow_owner_demo_login", True)

    # 1. Không có token -> 401
    unauthed = await _call(db, "GET", "/api/admin/overview")
    assert unauthed.status_code == 401

    # 2. Dùng token của khách hàng -> 403 (chống leo thang đặc quyền)
    cust_token = auth_core.issue_token(1, auth_core.hash_password("custpass1"))
    forbidden = await _call(
        db, "GET", "/api/admin/overview", headers={"Authorization": f"Bearer {cust_token}"}
    )
    assert forbidden.status_code == 403
    assert "khách hàng" in forbidden.json()["detail"].lower()

    # 3. Sai mật khẩu -> 401
    bad_login = await _call(
        db,
        "POST",
        "/api/admin/auth/login",
        json={"username": settings.owner_username, "password": "wrong-password"},
    )
    assert bad_login.status_code == 401

    # 4. Đúng mật khẩu -> 200 kèm token v2_owner
    ok_login = await _call(
        db,
        "POST",
        "/api/admin/auth/login",
        json={"username": settings.owner_username, "password": "owner-secret-999"},
    )
    assert ok_login.status_code == 200
    owner_token = ok_login.json()["token"]
    assert read_owner_token(owner_token) is not None

    # 5. Đổi OWNER_PASSWORD -> token cũ tự mất hiệu lực
    monkeypatch.setattr(settings, "owner_password", SecretStr("rotated-secret-111"))
    revoked = await _call(
        db, "GET", "/api/admin/overview", headers={"Authorization": f"Bearer {owner_token}"}
    )
    assert revoked.status_code == 401


async def test_owner_demo_login_respects_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _FakeAdminDB()
    monkeypatch.setattr(settings, "allow_owner_demo_login", True)
    monkeypatch.setattr(settings, "owner_password", SecretStr("prod-secret"))

    # Khi cấu hình OWNER_PASSWORD, demo login tự động khóa kể cả allow_owner_demo_login=True
    cfg = await _call(db, "GET", "/api/admin/auth/config")
    assert cfg.status_code == 200
    assert cfg.json()["demo_login_enabled"] is False
    assert cfg.json()["owner_username_hint"] is None

    denied = await _call(db, "POST", "/api/admin/auth/demo")
    assert denied.status_code == 403

    # Legacy /api/approvals cũng tự khóa khi OWNER_PASSWORD được đặt
    legacy_denied = await _call(db, "GET", "/api/approvals")
    assert legacy_denied.status_code == 401

    # Khi để trống OWNER_PASSWORD và bật allow_owner_demo_login=True -> cho phép vào demo
    monkeypatch.setattr(settings, "owner_password", SecretStr(""))
    ok_demo = await _call(db, "POST", "/api/admin/auth/demo")
    assert ok_demo.status_code == 200
    assert ok_demo.json()["owner"]["auth_mode"] == "demo"

    headers = {"Authorization": f"Bearer {ok_demo.json()['token']}"}
    assert (await _call(db, "GET", "/api/admin/me", headers=headers)).status_code == 200

    # Vừa đặt OWNER_PASSWORD hoặc tắt cờ demo -> token demo cũ lập tức mất hiệu lực (401)
    monkeypatch.setattr(settings, "owner_password", SecretStr("prod-secret"))
    assert (await _call(db, "GET", "/api/admin/me", headers=headers)).status_code == 401
    monkeypatch.setattr(settings, "owner_password", SecretStr(""))
    monkeypatch.setattr(settings, "allow_owner_demo_login", False)
    assert (await _call(db, "GET", "/api/admin/me", headers=headers)).status_code == 401


async def test_admin_overview_approvals_inventory_warranty_and_traces(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "owner_password", SecretStr(""))
    monkeypatch.setattr(settings, "allow_owner_demo_login", True)
    db = _FakeAdminDB()
    token = issue_owner_token(auth_mode="demo")
    headers = {"Authorization": f"Bearer {token}"}

    # Overview integer VND sums & metrics
    ov = await _call(db, "GET", "/api/admin/overview", headers=headers)
    assert ov.status_code == 200
    data = ov.json()
    assert data["pending_approvals_count"] == 2
    assert data["pending_b2b_count"] == 1
    assert data["pending_receipt_count"] == 1
    assert data["paid_revenue_vnd"] == 1_890_000
    assert data["pending_revenue_vnd"] == 28_350_000
    assert data["review_required_orders_count"] == 1
    assert data["out_of_stock_count"] == 1
    assert data["low_stock_count"] == 1
    assert data["open_warranty_count"] == 1
    assert data["guardrail_retried_count"] == 1
    assert data["avg_latency_ms"] == 420

    # Enriched approvals with B2B preview & Receipt Lab context
    aps = await _call(db, "GET", "/api/admin/approvals", headers=headers)
    assert aps.status_code == 200
    by_code = {it["code"]: it for it in aps.json()["items"]}
    assert by_code["AP-0001"]["order_context"]["preview_discount_vnd"] == 4_252_500
    assert by_code["AP-0001"]["order_context"]["preview_total_vnd"] == 24_097_500
    assert by_code["AP-0002"]["receipt_context"]["receipt_risk"] == "duplicate_tx_ref"
    assert (
        by_code["AP-0002"]["receipt_context"]["image_url"]
        == "/api/uploads/sample:bill_duplicate_txref.png"
    )
    assert len(by_code["AP-0002"]["receipt_context"]["ledger_rows"]) == 1

    # Backend Decimal preview discount endpoint (BR-01)
    prev = await _call(
        db, "GET", "/api/admin/approvals/AP-0001/preview-discount?pct=12", headers=headers
    )
    assert prev.status_code == 200
    assert prev.json()["discount_vnd"] == 3_402_000
    assert prev.json()["total_vnd"] == 24_948_000

    # Inventory maps CHG-003 REPLACES -> CHG-002 (bidirectional hint when CHG-002 stock == 0)
    inv = await _call(db, "GET", "/api/admin/inventory", headers=headers)
    assert inv.status_code == 200
    inv_map = {it["sku"]: it for it in inv.json()["items"]}
    assert inv_map["CHG-002"]["replacements"][0]["sku"] == "CHG-003"

    # Orders & Receipts
    ords = await _call(db, "GET", "/api/admin/orders", headers=headers)
    assert ords.status_code == 200
    ord_map = {o["order_code"]: o for o in ords.json()["items"]}
    assert len(ord_map["DH-0001"]["receipts"]) == 1

    # Warranty update appends Owner note and updates status
    patch_res = await _call(
        db,
        "PATCH",
        "/api/admin/tickets/BH-0001",
        headers=headers,
        json={"status": "in_progress", "owner_note": "Đã gửi firmware mới cho khách"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["status"] == "in_progress"
    assert "[Chủ shop · in_progress]" in patch_res.json()["comments"][-1]["text"]

    # X-Ray traces
    tr = await _call(db, "GET", "/api/admin/traces", headers=headers)
    assert tr.status_code == 200
    sess = tr.json()["items"][0]
    assert sess["retried_count"] == 1
    assert sess["turns"][0]["tools"][0]["name"] == "verify_payment_receipt"
    assert sess["turns"][0]["image_url"] == "/api/uploads/sample:bill_duplicate_txref.png"

    # Refunded/cancelled paid orders must NOT inflate paid_revenue_vnd on Overview KPI
    db.orders.append(
        Order(
            id=4,
            order_code="DH-0099",
            customer_id=2,
            items=[],
            subtotal=999_000,
            discount=0,
            total=999_000,
            payment_method="vietqr",
            payment_status="paid",
            order_status="refund_approved",
            shipping_address="Test",
            created_at=datetime.now(UTC),
        )
    )
    ov_after = await _call(db, "GET", "/api/admin/overview", headers=headers)
    assert ov_after.json()["paid_revenue_vnd"] == 1_890_000
    assert ov_after.json()["paid_orders_count"] == 1

    # Unlinked draft-cart B2B discount ticket gets full item breakdown & live VND preview
    db.tickets.append(
        Ticket(
            id=9,
            code="AP-0009",
            kind="approval",
            order_code=None,
            status="pending",
            priority="normal",
            summary="Giỏ nháp CHG-003 × 10 xin giảm 15%",
            payload={
                "approval_kind": "b2b_discount",
                "requested_discount_pct": 15,
                "draft_session_id": "sess-draft",
                "draft_items": {"CHG-003": 10},
            },
            comments=[],
            created_at=datetime.now(UTC),
        )
    )
    aps_draft = await _call(db, "GET", "/api/admin/approvals", headers=headers)
    draft_item = next(it for it in aps_draft.json()["items"] if it["code"] == "AP-0009")
    assert draft_item["order_context"]["order_status"] == "draft"
    assert draft_item["order_context"]["subtotal"] == 12_900_000
    assert draft_item["order_context"]["preview_total_vnd"] == 10_965_000

    draft_prev = await _call(
        db, "GET", "/api/admin/approvals/AP-0009/preview-discount?pct=20", headers=headers
    )
    assert draft_prev.status_code == 200
    assert draft_prev.json()["discount_vnd"] == 2_580_000
    assert draft_prev.json()["total_vnd"] == 10_320_000


async def test_admin_approve_delegates_to_decide_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "owner_password", SecretStr(""))
    monkeypatch.setattr(settings, "allow_owner_demo_login", True)
    db = _FakeAdminDB()
    token = issue_owner_token(auth_mode="demo")
    captured: dict[str, Any] = {}

    async def _fake_decide(
        *, code: str, decision: str, req: Any, background_tasks: Any = None
    ) -> SimpleNamespace:
        captured["code"] = code
        captured["decision"] = decision
        captured["req"] = req
        return SimpleNamespace(
            ok=True,
            approval={
                "id": 2,
                "code": code,
                "approval_kind": "b2b_discount",
                "order_code": "DH-0002",
                "status": decision,
                "priority": "normal",
                "summary": "Ok",
                "requested_discount_pct": 15,
                "approved_discount_pct": 12,
                "reviewer_note": "Chốt 12%",
                "reviewed_at": "2026-11-27T09:05:00+00:00",
                "comments": [],
                "created_at": "2026-11-27T09:00:00+00:00",
            },
            order_updated=True,
            message="Chủ shop đã duyệt yêu cầu AP-0001.",
        )

    monkeypatch.setattr(admin_api, "_decide_approval", _fake_decide)
    resp = await _call(
        db,
        "POST",
        "/api/admin/approvals/AP-0001/approve",
        headers={"Authorization": f"Bearer {token}"},
        json={"approved_discount_pct": 12, "reviewer_note": "Chốt 12%"},
    )
    assert resp.status_code == 200
    assert captured["code"] == "AP-0001"
    assert captured["decision"] == "approved"
    assert captured["req"].approved_discount_pct == 12


def test_owner_demo_is_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ALLOW_OWNER_DEMO_LOGIN", raising=False)
    assert Settings(_env_file=None).allow_owner_demo_login is False


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/approvals"),
        ("POST", "/api/approvals/AP-9999/approve"),
        ("POST", "/api/approvals/AP-9999/reject"),
    ],
)
async def test_legacy_approvals_require_owner_even_without_password_configured(
    method: str,
    path: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "owner_password", SecretStr(""))

    def unexpected_session() -> None:
        pytest.fail("An unauthenticated approval request must not access the database")

    monkeypatch.setattr("app.api.approvals.SessionLocal", unexpected_session)
    db = _FakeAdminDB()
    assert (await _call(db, method, path)).status_code == 401


async def test_password_owner_token_requires_configured_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "owner_password", SecretStr(""))
    monkeypatch.setattr(settings, "allow_owner_demo_login", False)
    db = _FakeAdminDB()
    headers = {"Authorization": f"Bearer {issue_owner_token()}"}
    assert (await _call(db, "GET", "/api/admin/me", headers=headers)).status_code == 401
