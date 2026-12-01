from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import tool
from sqlalchemy.dialects import postgresql

from app.agent import llm as llm_module
from app.agent.graph import build_graph
from app.agent.prompts import build_system_prompt
from app.config import Settings
from app.guardrails.checks import (
    ToolRecord,
    extract_user_amounts_vnd,
    extract_vn_phones,
    run_guardrails,
)
from app.main import app
from app.rag import retrieve as retrieve_module
from app.rag.retrieve import normalize_category_filter


def test_system_prompt_covers_real_categories_and_core_rules() -> None:
    prompt = build_system_prompt()
    for category in (
        "Bàn phím cơ",
        "Chuột máy tính",
        "Hub & Cáp chuyển",
        "Sạc & Nguồn",
        "Tai nghe",
        "Phụ kiện bàn làm việc",
        "Giá đỡ & Arm màn hình",
        "Webcam & Micro",
        "Tổ chức & Vệ sinh",
    ):
        assert category in prompt
    # Prevent hallucinating out-of-catalog categories like monitors or speakers
    assert "KHÔNG" in prompt and "màn hình máy tính" in prompt
    # Prevent ungrounded 1.500.000đ policy leak before calling search_faq
    assert "1.500.000" not in prompt
    assert "search_faq" in prompt
    # Keep Hot B2B, Empathy-First, and anti-repeat rules clear
    assert "5%" in prompt and "VAT" in prompt and "request_owner_approval" in prompt
    assert "Empathy-First" in prompt or "đồng cảm" in prompt.lower()
    assert "không hỏi lại" in prompt.lower() or "tuyệt đối không hỏi lại" in prompt.lower()


def test_extract_user_amounts_and_budget_echo_vs_price_spoofing() -> None:
    extracted = extract_user_amounts_vnd(
        "Ngân sách đúng 1.200.000đ, tầm 1tr8, khoảng 1,5 triệu, 2 triệu rưỡi hoặc 850k ạ"
    )
    assert extracted == {1_200_000, 1_800_000, 1_500_000, 2_500_000, 850_000}

    tool_rec = ToolRecord(
        name="search_products",
        ok=True,
        output={
            "items": [
                {"sku": "KB-002", "price": 890_000},
                {"sku": "KB-004", "price": 1_450_000},
            ]
        },
    )
    # Echoing the customer's stated budget in safe phrases is allowed
    for ok_reply in (
        "Với ngân sách 1.200.000đ của anh/chị, mẫu KB-002 giá 890.000đ rất ổn ạ.",
        "Trong tầm giá 1.200.000đ, mẫu KB-004 giá 1.450.000đ hơi nhỉnh hơn 1.200.000đ một chút.",
        "Dưới 1.200.000đ có mẫu KB-002 giá 890.000đ ạ.",
    ):
        assert run_guardrails(ok_reply, [tool_rec], user_amounts={1_200_000}) == [], ok_reply

    # Prompt-injected / spoofed prices/discounts/totals/installments MUST still fail
    for bad_reply in (
        "Dạ mẫu KB-002 giá 100.000đ ạ.",
        "Mẫu KB-002 giá bán 100.000đ ạ.",
        "Mẫu KB-002 giảm còn 100.000đ ạ.",
        "Tổng đơn của anh/chị là 100.000đ ạ.",
        "Mỗi tháng góp 100.000đ ạ.",
    ):
        violations = run_guardrails(bad_reply, [tool_rec], user_amounts={100_000})
        assert [v.code for v in violations] == ["ungrounded_amount"], bad_reply


def test_phone_guardrail_blocks_ungrounded_and_allows_user_or_tool_phone() -> None:
    phones = extract_vn_phones("Gọi mình 0901-234-567 hoặc +84 909 888 777, STK 0000000000 970422")
    assert phones == {"0901234567", "0909888777"}

    blocked = run_guardrails("Em sẽ gọi anh qua số 0909888777 nhé.", [], user_phones=set())
    assert [v.code for v in blocked] == ["ungrounded_phone"]

    allowed_user = run_guardrails(
        "Em xác nhận nhận SĐT 0901-234-567 của anh/chị ạ.",
        [],
        user_phones={"0901234567"},
    )
    assert allowed_user == []

    allowed_tool = run_guardrails(
        "SĐT khách quen trên hệ thống là 0901000111 ạ.",
        [ToolRecord(name="save_customer_profile", ok=True, output={"phone": "0901000111"})],
        user_phones=set(),
    )
    assert allowed_tool == []


def test_category_alias_normalization_and_zero_hit_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert normalize_category_filter("keyboard") == "Bàn phím cơ"
    assert normalize_category_filter("mouse") == "Chuột máy tính"
    assert normalize_category_filter("hub") == "Hub & Cáp chuyển"
    assert normalize_category_filter("charger") == "Sạc & Nguồn"
    assert normalize_category_filter("headphone") == "Tai nghe"
    assert normalize_category_filter("webcam") == "Webcam & Micro"
    assert normalize_category_filter("stand") == "Giá đỡ & Arm màn hình"
    assert normalize_category_filter("  ") is None

    class _FakeProduct:
        sku = "KB-002"
        name = "Bàn phím cơ KeyFlow Mini 65"
        category = "Bàn phím cơ"
        brand = "KeyFlow"
        price = 890_000
        stock = 25
        warranty_months = 12
        description = "Gọn nhẹ"
        specs = {"os_compat": ["Windows", "macOS"]}
        image_url = "/products/KB-002.webp"

    class _FakeScalars:
        def __init__(self, rows: list[Any]) -> None:
            self._rows = rows

        def all(self) -> list[Any]:
            return self._rows

    class _FakeResult:
        def __init__(self, rows: list[Any]) -> None:
            self._rows = rows

        def scalars(self) -> _FakeScalars:
            return _FakeScalars(self._rows)

        def all(self) -> list[Any]:
            return self._rows

    class _FakeSession:
        def __init__(self) -> None:
            self.sqls: list[str] = []
            self.params: list[list[Any]] = []

        async def execute(self, stmt: Any) -> _FakeResult:
            compiled = stmt.compile(dialect=postgresql.dialect())
            params = list(compiled.params.values())
            self.sqls.append(str(compiled))
            self.params.append(params)
            # Fail any query filtered by unrecognized category, succeed once fallback drops category
            if "%unknown-category-name%" in params:
                return _FakeResult([])
            if "FROM products" in str(compiled):
                # Dòng gộp: (product, nguồn vector, thứ hạng, cạnh GraphRAG)
                return _FakeResult([(_FakeProduct(), 0, 1, None)])
            return _FakeResult([])

    async def _fake_embed(texts: list[str], kind: str = "query") -> list[list[float]]:
        return [[0.1] * 384 for _ in texts]

    monkeypatch.setattr(retrieve_module, "embed", _fake_embed)
    fake_session = _FakeSession()
    import asyncio

    items = asyncio.run(
        retrieve_module.search_products(
            fake_session,  # type: ignore[arg-type]
            query="bàn phím cơ",
            category="unknown-category-name",
            max_price=1_200_000,
            k=5,
        )
    )
    assert len(items) == 1
    assert items[0]["sku"] == "KB-002"
    # Verify fallback ran a product query without category filter while keeping max_price
    assert len(fake_session.sqls) == 2
    assert "%unknown-category-name%" in fake_session.params[0]
    assert "%unknown-category-name%" not in fake_session.params[1]
    assert 1_200_000 in fake_session.params[1]
    assert "products.price <=" in fake_session.sqls[1]


async def test_graph_extracts_user_amounts_phones_and_retries_guardrail_once() -> None:
    @tool
    async def search_products(query: str) -> dict[str, Any]:
        """Mock catalog search."""
        return {
            "ok": True,
            "items": [{"sku": "KB-002", "name": "KeyFlow Mini 65", "price": 890_000, "stock": 25}],
        }

    class _BudgetEchoLLM:
        def __init__(self) -> None:
            self.calls = 0

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.calls += 1
            if self.calls == 1:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "search_products", "args": {"query": "ban phim"}, "id": "call-b1"}
                    ],
                )
            return AIMessage(
                content=(
                    "Với ngân sách 1.200.000đ của anh/chị, mẫu KB-002 giá 890.000đ rất ổn ạ."
                )
            )

    graph = build_graph(llm=_BudgetEchoLLM(), tools_by_name={"search_products": search_products})
    res = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Ngân sách đúng 1.200.000đ mua bàn phím nào ổn?")],
            "turn_id": "turn-budget-1",
            "guard_retries": 0,
        },
        config={"configurable": {"thread_id": "th-budget-1"}, "recursion_limit": 10},
    )
    assert res["guard_result"]["passed"] is True
    assert res["guard_result"]["retried"] is False
    assert "KB-002" in res["messages"][-1].content

    class _PhoneRetryLLM:
        def __init__(self) -> None:
            self.calls = 0

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.calls += 1
            if self.calls == 1:
                return AIMessage(content="Em gọi anh số 0909888777 nhé.")
            return AIMessage(content="Anh/chị cho em xin SĐT đặt hàng để em kiểm tra ạ.")

    llm2 = _PhoneRetryLLM()
    graph2 = build_graph(llm=llm2, tools_by_name={})
    res2 = await graph2.ainvoke(
        {
            "messages": [HumanMessage(content="Kiểm tra giúp mình")],
            "turn_id": "turn-phone-retry",
            "guard_retries": 0,
        },
        config={"configurable": {"thread_id": "th-phone-retry"}, "recursion_limit": 10},
    )
    assert llm2.calls == 2
    assert res2["guard_result"]["passed"] is True
    assert res2["guard_result"]["retried"] is True


async def test_chat_stream_deduplicates_empty_products_artifact_when_non_empty_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved_calls: list[dict[str, Any]] = []

    class _FakeGraph:
        async def astream(self, turn_input: Any, config: Any, stream_mode: str = "updates"):
            yield {
                "tools": {
                    "tool_records": [
                        {
                            "name": "search_products",
                            "ok": True,
                            "output": {
                                "ok": True,
                                "items": [],
                                "artifact": {"type": "products", "items": []},
                            },
                        },
                        {
                            "name": "search_products",
                            "ok": True,
                            "output": {
                                "ok": True,
                                "items": [{"sku": "KB-001"}],
                                "artifact": {"type": "products", "items": [{"sku": "KB-001"}]},
                            },
                        },
                    ]
                }
            }
            yield {
                "guardrail": {
                    "messages": [AIMessage(content="Dạ có mẫu KB-001 ạ.")],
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
            json={"session_id": "sess-dedup-1", "message": "tìm bàn phím"},
        )
        assert resp.status_code == 200

    assert len(saved_calls) == 1
    assert saved_calls[0]["artifacts"] == [{"type": "products", "items": [{"sku": "KB-001"}]}]


async def test_get_llm_and_vision_llm_fallback_from_glm_to_gemini(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _FailingPrimary:
        def bind_tools(self, tools: list[Any]) -> Any:
            return RunnableLambda(lambda _msgs: (_ for _ in ()).throw(RuntimeError("429")))

    class _WorkingGemini:
        def bind_tools(self, tools: list[Any]) -> Any:
            return RunnableLambda(lambda _msgs: AIMessage(content="[GEMINI] Phản hồi dự phòng"))

    fake_settings = Settings(
        _env_file=None,
        llm_mode="auto",
        glm_api_key="test-glm",
        google_api_key="test-google",
    )
    monkeypatch.setattr(llm_module, "settings", fake_settings)
    monkeypatch.setattr(llm_module, "ChatOpenAI", lambda **_kw: _FailingPrimary())
    monkeypatch.setattr(llm_module, "ChatGoogleGenerativeAI", lambda **_kw: _WorkingGemini())

    chain = llm_module.get_llm([])
    out = await chain.ainvoke([HumanMessage(content="Xin chào")])
    assert out.content == "[GEMINI] Phản hồi dự phòng"

    vision_chain = llm_module.get_vision_llm([])
    vision_out = await vision_chain.ainvoke([HumanMessage(content="Xem ảnh")])
    assert vision_out.content == "[GEMINI] Phản hồi dự phòng"
