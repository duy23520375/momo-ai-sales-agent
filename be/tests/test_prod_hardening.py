import ssl
from types import SimpleNamespace
from typing import Any

import pytest

from app.agent.checkpoint import normalize_psycopg_conninfo
from app.agent.tools import approvals as approvals_tool
from app.agent.tools import customer as customer_tool
from app.agent.tools import payments as receipt_tool
from app.config import Settings, settings
from app.db import normalize_asyncpg_engine_config
from app.guardrails.checks import ToolRecord, run_guardrails
from app.models import PaymentReceipt
from app.rag.retrieve import _fuse_rrf_products, escape_ilike
from app.services.receipt_core import (
    ReceiptExtraction,
    verify_and_reconcile_receipt_in_session,
)
from tests.test_verify_receipt import _FakeReceiptSession, _make_order

# ───────────────────────────── Neon TLS / PgBouncer ─────────────────────────────


def test_neon_asyncpg_url_maps_tls_and_disables_statement_cache_on_pooler() -> None:
    neon_url = (
        "postgres://neondb_owner:secret@ep-cool-sky-pooler.ap-southeast-1.aws.neon.tech"
        "/neondb?sslmode=require&channel_binding=require"
    )
    norm_url, connect_args = normalize_asyncpg_engine_config(neon_url)
    assert norm_url.startswith("postgresql+asyncpg://neondb_owner:secret@ep-cool-sky-pooler.")
    assert "sslmode=" not in norm_url
    assert "channel_binding=" not in norm_url
    assert isinstance(connect_args["ssl"], ssl.SSLContext)
    assert connect_args["statement_cache_size"] == 0


def test_direct_asyncpg_url_can_disable_tls() -> None:
    norm_url, connect_args = normalize_asyncpg_engine_config(
        "postgresql://user:pw@db.internal:5432/techdesk?sslmode=disable"
    )
    assert norm_url.startswith("postgresql+asyncpg://user:pw@db.internal:5432/techdesk")
    assert "sslmode" not in norm_url
    assert connect_args["ssl"] is False
    assert "statement_cache_size" not in connect_args


def test_psycopg_conninfo_translates_asyncpg_ssl_param() -> None:
    conninfo = normalize_psycopg_conninfo(
        "postgresql+asyncpg://user:pw@ep-x-pooler.neon.tech/neondb"
        "?ssl=require&statement_cache_size=0"
    )
    assert conninfo.startswith("postgresql://user:pw@ep-x-pooler.neon.tech/neondb")
    assert "sslmode=require" in conninfo
    assert "?ssl=" not in conninfo and "&ssl=" not in conninfo
    assert "statement_cache_size" not in conninfo


# ───────────────────────────── Owner demo auto-disable ─────────────────────────────


def test_owner_password_auto_disables_demo_login() -> None:
    cfg = Settings(_env_file=None, allow_owner_demo_login=True, owner_password="")
    assert cfg.owner_demo_login_effective is True
    cfg_prod = Settings(_env_file=None, allow_owner_demo_login=True, owner_password="prod-secret")
    assert cfg_prod.owner_demo_login_effective is False


# ───────────────────────────── Guardrails ─────────────────────────────

_KB_RECORDS = [
    ToolRecord(
        name="search_products",
        ok=True,
        output={
            "items": [{"sku": "KB-001", "price": 1_890_000}],
            "warnings": ["UNKNOWN_SKU:XYZ-999"],
            "error": "ORDER_NOT_FOUND:DH-9999",
        },
    )
]


def _codes(reply: str) -> list[str]:
    return [v.code for v in run_guardrails(reply, _KB_RECORDS)]


def test_guardrails_lowercase_dong_blocked_but_street_names_kept() -> None:
    assert _codes("Mẫu KB-001 giảm còn 1.550.000 đồng ạ.") == ["ungrounded_amount"]
    assert (
        _codes(
            "Shop giao về 1.000 Đồng Khởi hoặc 1.000 Đ. Nguyễn Văn Linh, "
            "mẫu KB-001 giá 1.890.000 đồng ạ."
        )
        == []
    )


def test_guardrails_shorthand_amounts_blocked_but_4k_spec_allowed() -> None:
    assert _codes("Mẫu KB-001 hôm nay giá chỉ 1,2 triệu ạ.") == ["ungrounded_amount"]
    assert _codes("Mẫu KB-001 đang khuyến mãi còn 850k ạ.") == ["ungrounded_amount"]
    assert _codes("Mẫu KB-001 giá 1.890.000đ, xuất màn hình 4K 60Hz tốt ạ.") == []


def test_guardrails_case_insensitive_codes_and_ignore_warning_fields() -> None:
    assert _codes("Anh/chị tham khảo thêm mẫu kb-999 nhé.") == ["unknown_sku"]
    assert _codes("Mã đơn của anh/chị là dh-8888 ạ.") == ["fabricated_action"]
    # SKU / mã đơn chỉ xuất hiện trong warnings/error KHÔNG được làm ground-truth.
    assert _codes("Shop còn sẵn mẫu XYZ-999 ạ.") == ["unknown_sku"]
    assert _codes("Đơn DH-9999 đang giao ạ.") == ["fabricated_action"]


# ───────────────────────────── Hybrid GraphRAG ─────────────────────────────


def test_escape_ilike_wildcards() -> None:
    assert escape_ilike("100%_GaN\\65W") == "100\\%\\_GaN\\\\65W"


def test_rrf_keeps_keyword_hits_when_vector_hits_fill_k() -> None:
    vec_hits = [
        SimpleNamespace(sku="HUB-001", name="PortLink Hub A", stock=10),
        SimpleNamespace(sku="HUB-002", name="PortLink Hub B", stock=8),
        SimpleNamespace(sku="HUB-003", name="PortLink Hub C", stock=6),
    ]
    kw_hits = [SimpleNamespace(sku="CHG-003", name="VoltGaN 65W Compact", stock=12)]
    fused = [p.sku for p in _fuse_rrf_products(vec_hits, kw_hits, "VoltGaN 65W", k=3)]
    assert len(fused) == 3
    assert fused[0] == "CHG-003"


# ───────────────────────────── IDOR & sample receipts ─────────────────────────────


class _Rows:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> "_Rows":
        return self

    def first(self) -> Any:
        return self._rows[0] if self._rows else None

    def all(self) -> list[Any]:
        return list(self._rows)


class _Begin:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_: Any) -> bool:
        return False


class _OwnedOrderSession:
    """Đơn DH-0005 thuộc customer_id=5 (SĐT 0905000555)."""

    def __init__(self) -> None:
        self.order = _make_order("DH-0005", customer_id=5)

    async def __aenter__(self) -> "_OwnedOrderSession":
        return self

    async def __aexit__(self, *_: Any) -> bool:
        return False

    def begin(self) -> _Begin:
        return _Begin()

    async def execute(self, stmt: Any) -> _Rows:
        sql = str(stmt)
        if "FROM orders" in sql:
            return _Rows([self.order])
        if "FROM customers" in sql:
            return _Rows(["0905000555"])
        return _Rows([])


@pytest.fixture
def owned_order(monkeypatch: pytest.MonkeyPatch) -> _OwnedOrderSession:
    fake = _OwnedOrderSession()
    monkeypatch.setattr(receipt_tool, "SessionLocal", lambda: fake)
    monkeypatch.setattr(approvals_tool, "SessionLocal", lambda: fake)
    monkeypatch.setattr(
        receipt_tool,
        "load_image_data_url",
        lambda ref: (SimpleNamespace(image_ref=ref), "data:image/png;base64,AA=="),
    )
    monkeypatch.setattr(settings, "llm_mode", "mock")
    monkeypatch.setattr(settings, "allow_payment_simulation", True)
    return fake


async def test_sample_receipt_blocked_in_live_mode_without_simulation(
    owned_order: _OwnedOrderSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(type(settings), "llm_mode_effective", property(lambda _self: "live"))
    monkeypatch.setattr(settings, "allow_payment_simulation", False)
    res = await receipt_tool.verify_payment_receipt.ainvoke(
        {"order_code": "DH-0005", "image_ref": "sample:bill_valid_DH0005.png"},
        config={"configurable": {"chat_session_id": "sess-live"}},
    )
    assert res["ok"] is False
    assert res["error"] == "SAMPLE_RECEIPT_DISABLED"


async def test_receipt_tool_blocks_stranger_session_without_owner_phone(
    owned_order: _OwnedOrderSession,
) -> None:
    res = await receipt_tool.verify_payment_receipt.ainvoke(
        {"order_code": "DH-0005", "image_ref": "img_any"},
        config={"configurable": {"chat_session_id": "attacker-sess"}},
    )
    assert res["ok"] is False
    assert res["error"] == "VERIFICATION_FAILED"

    wrong_phone = await receipt_tool.verify_payment_receipt.ainvoke(
        {"order_code": "DH-0005", "image_ref": "img_any", "phone": "0909999999"},
        config={"configurable": {"chat_session_id": "attacker-sess"}},
    )
    assert wrong_phone["error"] == "VERIFICATION_FAILED"


async def test_approval_tool_blocks_other_customers_order(
    owned_order: _OwnedOrderSession,
) -> None:
    res = await approvals_tool.request_owner_approval.ainvoke(
        {
            "kind": "refund_exception",
            "order_code": "DH-0005",
            "summary": "Xin hoàn tiền đơn của người khác",
        },
        config={"configurable": {"chat_session_id": "user-a-sess", "customer_id": 1}},
    )
    assert res["ok"] is False
    assert res["error"] == "VERIFICATION_FAILED"


class _ConflictCustomerSession:
    async def __aenter__(self) -> "_ConflictCustomerSession":
        return self

    async def __aexit__(self, *_: Any) -> bool:
        return False

    def begin(self) -> _Begin:
        return _Begin()

    async def execute(self, stmt: Any) -> Any:
        # ON CONFLICT ... WHERE customers.id = :auth_id không khớp -> không trả hàng nào.
        assert "customers.id = " in str(stmt)
        return SimpleNamespace(mappings=lambda: _Rows([]))


async def test_logged_in_customer_cannot_take_over_other_phone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(customer_tool, "SessionLocal", lambda: _ConflictCustomerSession())
    res = await customer_tool.save_customer_profile.ainvoke(
        {"phone": "0902000222", "name": "Kẻ Tấn Công"},
        config={"configurable": {"customer_id": 1, "chat_session_id": "sess-a"}},
    )
    assert res["ok"] is False
    assert res["error"] == "ACCOUNT_PROTECTED"
    assert "0902000222" not in str(res)


# ───────────────────────────── Same-order duplicate tx_ref ─────────────────────────────


async def test_same_order_duplicate_tx_ref_on_unpaid_order_escalates() -> None:
    order = _make_order("DH-0005", total=2_280_000)
    prior = PaymentReceipt(
        order_code="DH-0005",
        tx_ref="FT26999888777",
        amount=2_280_000,
        content="DH-0005",
        risk_status="tampered",
        risk_reason="Ảnh nghi chỉnh sửa",
    )
    session = _FakeReceiptSession(orders=[order], receipts=[prior])
    extracted = ReceiptExtraction(
        tx_ref="FT26999888777",
        amount=2_280_000,
        memo="DH-0005",
        receiver_account=settings.shop_account_no,
        bank_name="MB",
        status="success",
    )
    res = await verify_and_reconcile_receipt_in_session(
        session,
        order_code="DH-0005",
        image_ref="img_reused_same_order",
        extracted=extracted,
        require_bank_webhook=False,
    )
    assert res["ok"] is True
    assert res["risk_status"] == "duplicate_tx_ref"
    assert order.payment_status == "review_required"
    assert res["approval_code"] and res["approval_code"].startswith("AP-")
