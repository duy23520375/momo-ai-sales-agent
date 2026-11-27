from types import SimpleNamespace

import pytest

from app.agent.tools.customer import save_customer_profile
from app.api.chat import _summarize_tool_output
from app.guardrails.checks import ToolRecord, run_guardrails
from app.services.customer_core import (
    CustomerUpsertData,
    normalize_customer_type,
    normalize_vn_phone,
    prepare_customer_upsert,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0901000111", "0901000111"),
        ("0381234567", "0381234567"),
        ("0561234567", "0561234567"),
        ("0701234567", "0701234567"),
        ("0811234567", "0811234567"),
        ("0901 000 111", "0901000111"),
        ("0901-000-111", "0901000111"),
        ("0901.000.111", "0901000111"),
        ("(0901) 000 111", "0901000111"),
        ("+84901000111", "0901000111"),
        ("+84 901-000-111", "0901000111"),
        ("84901000111", "0901000111"),
    ],
)
def test_normalize_vn_phone_valid(raw: str, expected: str):
    assert normalize_vn_phone(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [None, "", "   ", "12345", "0123456789", "09010001119", "0901abc111"],
)
def test_normalize_vn_phone_invalid(raw: str | None):
    assert normalize_vn_phone(raw) is None


def test_normalize_customer_type():
    assert normalize_customer_type(None) is None
    assert normalize_customer_type("") is None
    assert normalize_customer_type("   ") is None
    for raw in ("retail", "B2C", "cá nhân", "lẻ"):
        assert normalize_customer_type(raw) == "retail"
    for raw in ("b2b", "B2B", "doanh nghiệp", "công ty", "sỉ", "hot b2b"):
        assert normalize_customer_type(raw) == "b2b"

    with pytest.raises(ValueError):
        normalize_customer_type("unknown_tier")


def test_prepare_customer_upsert_errors():
    data, err = prepare_customer_upsert(phone=None)
    assert data is None
    assert err is not None and err["ok"] is False and err["error"] == "MISSING_PHONE"

    data, err = prepare_customer_upsert(phone="   ")
    assert data is None
    assert err is not None and err["error"] == "MISSING_PHONE"

    data, err = prepare_customer_upsert(phone="0123456789")
    assert data is None
    assert err is not None and err["error"] == "INVALID_PHONE"

    data, err = prepare_customer_upsert(phone="0901000111", budget=0)
    assert data is None
    assert err is not None and err["error"] == "INVALID_BUDGET"

    data, err = prepare_customer_upsert(phone="0901000111", budget=-500)
    assert data is None
    assert err is not None and err["error"] == "INVALID_BUDGET"

    data, err = prepare_customer_upsert(phone="0901000111", budget=True)
    assert data is None
    assert err is not None and err["error"] == "INVALID_BUDGET"

    data, err = prepare_customer_upsert(phone="0901000111", budget=1.5)
    assert data is None
    assert err is not None and err["error"] == "INVALID_BUDGET"

    data, err = prepare_customer_upsert(phone="0901000111", email="not-an-email")
    assert data is None
    assert err is not None and err["error"] == "INVALID_EMAIL"

    data, err = prepare_customer_upsert(phone="0901000111", email="user@localhost")
    assert data is None
    assert err is not None and err["error"] == "INVALID_EMAIL"

    data, err = prepare_customer_upsert(phone="0901000111", customer_type="unknown_tier")
    assert data is None
    assert err is not None and err["error"] == "INVALID_CUSTOMER_TYPE"


def test_prepare_customer_upsert_valid_cases():
    data, err = prepare_customer_upsert(
        phone="+84 901 000 111",
        name="  Nguyễn Minh Anh  ",
        device="MacBook Pro M3",
        budget=2_000_000,
        notes="  Thích phím gõ êm  ",
    )
    assert err is None
    assert data == CustomerUpsertData(
        phone="0901000111",
        name="Nguyễn Minh Anh",
        email=None,
        customer_type=None,
        profile_patch={
            "device": "MacBook Pro M3",
            "budget": 2_000_000,
            "notes": "Thích phím gõ êm",
        },
    )

    b2b_data, b2b_err = prepare_customer_upsert(
        phone="0902000222",
        company="NovaTech",
        tax_id="0312345678",
        address="Tầng 8, Quận 10, TP.HCM",
        email="null",
        notes=" Cần xuất VAT ",
    )
    assert b2b_err is None
    assert b2b_data is not None
    assert b2b_data.customer_type == "b2b"
    assert b2b_data.email is None
    assert b2b_data.profile_patch == {
        "company": "NovaTech",
        "tax_id": "0312345678",
        "address": "Tầng 8, Quận 10, TP.HCM",
        "notes": "Cần xuất VAT",
    }

    explicit_retail, retail_err = prepare_customer_upsert(
        phone="0902000222",
        company="NovaTech",
        customer_type="retail",
    )
    assert retail_err is None
    assert explicit_retail is not None
    assert explicit_retail.customer_type == "retail"
    assert explicit_retail.profile_patch == {"company": "NovaTech"}

    lookup_data, lookup_err = prepare_customer_upsert(phone="0901000111")
    assert lookup_err is None
    assert lookup_data == CustomerUpsertData(
        phone="0901000111",
        name=None,
        email=None,
        customer_type=None,
        profile_patch={},
    )


def test_summarize_tool_output_customer():
    assert (
        _summarize_tool_output(
            "save_customer_profile",
            True,
            {"returning": True, "customer": {"name": "Nguyễn Minh Anh"}},
        )
        == "Khách quen: Nguyễn Minh Anh"
    )
    assert (
        _summarize_tool_output(
            "save_customer_profile",
            True,
            {"returning": False, "customer": {"name": "Lê Văn Nam"}},
        )
        == "Đã lưu hồ sơ: Lê Văn Nam"
    )
    assert (
        _summarize_tool_output(
            "save_customer_profile",
            False,
            {"error": "INVALID_PHONE", "message": "SĐT không hợp lệ"},
        )
        == "INVALID_PHONE"
    )


class _FakeMappingsResult:
    def __init__(self, row: dict):
        self._row = row

    def one(self) -> dict:
        return self._row

    def first(self) -> dict:
        return self._row


class _FakeScalarResult:
    def __init__(self, values: list[object]):
        self._values = values

    def first(self) -> object | None:
        return self._values[0] if self._values else None


class _FakeExecuteResult:
    def __init__(self, row: dict | None = None, scalar_rows: list[object] | None = None):
        self._row = row
        self._scalar_rows = scalar_rows or []

    def mappings(self) -> _FakeMappingsResult:
        assert self._row is not None
        return _FakeMappingsResult(self._row)

    def scalars(self) -> _FakeScalarResult:
        return _FakeScalarResult(self._scalar_rows)


class _FakeBeginCtx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeAsyncSession:
    def __init__(
        self,
        row: dict | None = None,
        order_count: int = 0,
        recent_order: object | None = None,
        exc: Exception | None = None,
    ):
        self._row = row
        self._order_count = order_count
        self._recent_order = recent_order
        self._exc = exc
        self.executed_stmts: list[object] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def begin(self) -> _FakeBeginCtx:
        return _FakeBeginCtx()

    async def execute(self, stmt):
        self.executed_stmts.append(stmt)
        if self._exc is not None:
            raise self._exc
        sql = str(stmt.compile())
        if "FROM orders" in sql:
            return _FakeExecuteResult(
                scalar_rows=[self._recent_order] if self._recent_order is not None else []
            )
        assert self._row is not None
        return _FakeExecuteResult(row=self._row)

    async def scalar(self, stmt):
        self.executed_stmts.append(stmt)
        return self._order_count


async def test_save_customer_profile_validation_error_skips_db(monkeypatch: pytest.MonkeyPatch):
    called = False

    def _boom():
        nonlocal called
        called = True
        return _FakeAsyncSession()

    monkeypatch.setattr("app.agent.tools.customer.SessionLocal", _boom)
    res = await save_customer_profile.ainvoke({"name": "Nam"})
    assert res["ok"] is False
    assert res["error"] == "MISSING_PHONE"
    assert called is False


async def test_save_customer_profile_new_customer(monkeypatch: pytest.MonkeyPatch):
    fake_row = {
        "id": 3,
        "name": "Lê Văn Nam",
        "phone": "0903000333",
        "email": None,
        "customer_type": "retail",
        "profile": {"device": "MacBook Air M2", "budget": 2_000_000},
        "is_new": True,
    }
    session = _FakeAsyncSession(row=fake_row, order_count=0)
    monkeypatch.setattr("app.agent.tools.customer.SessionLocal", lambda: session)

    res = await save_customer_profile.ainvoke(
        {
            "name": "Lê Văn Nam",
            "phone": "+84 903 000 333",
            "device": "MacBook Air M2",
            "budget": 2_000_000,
        }
    )
    assert res["ok"] is True
    assert res["returning"] is False
    assert res["past_order_count"] == 0
    assert res["customer"] == {
        "id": 3,
        "name": "Lê Văn Nam",
        "phone": "0903000333",
        "email": None,
        "customer_type": "retail",
        "profile": {"device": "MacBook Air M2", "budget": 2_000_000},
    }
    assert "Lê Văn Nam" in res["message"]
    assert len(session.executed_stmts) == 2
    assert "is_new" in session.executed_stmts[0].exported_columns


async def test_save_customer_profile_returning_customer_and_guardrail(
    monkeypatch: pytest.MonkeyPatch,
):
    fake_row = {
        "id": 1,
        "name": "Nguyễn Minh Anh",
        "phone": "0901000111",
        "email": "minhanh.demo@example.com",
        "customer_type": "retail",
        "profile": {
            "device": "MacBook Pro M3",
            "budget": 2_000_000,
            "preferences": "Thích bàn phím gõ êm, setup gọn nhẹ",
        },
        "is_new": False,
    }
    recent = SimpleNamespace(
        order_code="DH-0001",
        total=1_890_000,
        order_status="delivered",
        payment_status="paid",
    )
    session = _FakeAsyncSession(row=fake_row, order_count=1, recent_order=recent)
    monkeypatch.setattr("app.agent.tools.customer.SessionLocal", lambda: session)

    res = await save_customer_profile.ainvoke({"phone": "0901000111", "budget": 2_000_000})
    assert res["ok"] is True
    assert res["returning"] is True
    assert res["past_order_count"] == 1
    assert res["recent_order"] == {
        "order_code": "DH-0001",
        "total": 1_890_000,
        "order_status": "delivered",
        "payment_status": "paid",
    }
    assert res["customer"]["name"] == "Nguyễn Minh Anh"
    assert res["customer"]["email"] == "minhanh.demo@example.com"
    assert "khách quen" in res["message"].lower()

    violations = run_guardrails(
        "Chào chị Nguyễn Minh Anh, ngân sách 2.000.000đ em sẽ tư vấn ngay ạ.",
        [ToolRecord(name="save_customer_profile", ok=True, output=res)],
    )
    assert violations == []


async def test_save_customer_profile_db_error_handled(monkeypatch: pytest.MonkeyPatch):
    session = _FakeAsyncSession(exc=RuntimeError("connection lost"))
    monkeypatch.setattr("app.agent.tools.customer.SessionLocal", lambda: session)

    res = await save_customer_profile.ainvoke({"phone": "0901000111"})
    assert res["ok"] is False
    assert res["error"] == "DB_ERROR"
    assert "vui lòng thử lại" in res["message"].lower()
