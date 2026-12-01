from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.agent.graph import _format_customer_context, build_graph
from app.main import app
from app.services import auth_core

PROFILE: dict[str, Any] = {
    "id": 5,
    "name": "Nguyễn Minh Anh",
    "phone": "0912345678",
    "email": "minhanh@example.com",
    "customer_type": "retail",
    "address": "12 Lê Lợi, Quận 1, TP.HCM",
    "company": None,
    "tax_id": None,
    "device": "MacBook Air M2",
    "recent_orders": [
        {
            "order_code": "DH-0007",
            "total": 1_890_000,
            "order_status": "confirmed",
            "payment_status": "paid",
            "created_at": "2026-11-20T10:00:00+00:00",
        }
    ],
}


class _CapturingLLM:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.system_prompts: list[str] = []

    async def ainvoke(self, messages: list[Any]) -> AIMessage:
        assert isinstance(messages[0], SystemMessage)
        self.system_prompts.append(str(messages[0].content))
        return AIMessage(content=self.reply)


def test_format_customer_context_lists_profile_and_confirmation_rule() -> None:
    block = _format_customer_context(PROFILE)
    for expected in (
        "KHÁCH HÀNG ĐÃ ĐĂNG NHẬP",
        "Nguyễn Minh Anh",
        "0912345678",
        "12 Lê Lợi, Quận 1, TP.HCM",
        "MacBook Air M2",
        "DH-0007",
    ):
        assert expected in block
    assert "xác nhận" in block
    # Hồ sơ không có giới tính: luôn "anh/chị" + tên, không đoán từ tên.
    assert "anh/chị Anh" in block and "KHÔNG gọi riêng" in block
    assert _format_customer_context(None) == ""


def test_format_customer_context_flags_missing_address() -> None:
    block = _format_customer_context({**PROFILE, "address": None, "recent_orders": []})
    assert "chưa có" in block


async def test_graph_injects_logged_in_profile_and_trusts_profile_phone() -> None:
    fetched: list[int] = []

    async def fetch_customer(
        customer_id: int, *, password_tag: str | None = None
    ) -> dict[str, Any] | None:
        fetched.append(customer_id)
        return PROFILE

    llm = _CapturingLLM(
        "Dạ chào anh/chị Minh Anh! Em giao tới 12 Lê Lợi, Quận 1, TP.HCM, "
        "SĐT 0912345678 như hồ sơ được không ạ?"
    )
    graph = build_graph(llm=llm, tools_by_name={}, customer_fetcher=fetch_customer)
    res = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Chào shop")],
            "turn_id": "turn-ctx-1",
            "guard_retries": 0,
        },
        config={
            "configurable": {"thread_id": "th-ctx-1", "customer_id": 5},
            "recursion_limit": 10,
        },
    )
    assert "KHÁCH HÀNG ĐÃ ĐĂNG NHẬP" in llm.system_prompts[0]
    # SĐT trong hồ sơ của chính khách không bị guardrail coi là bịa.
    assert res["guard_result"]["passed"] is True
    assert fetched and set(fetched) == {5}


async def test_graph_without_login_has_no_profile_block() -> None:
    async def fetch_customer(
        customer_id: int, *, password_tag: str | None = None
    ) -> dict[str, Any] | None:
        raise AssertionError("must not fetch without customer_id")

    llm = _CapturingLLM("Dạ chào anh/chị, em có thể giúp gì ạ?")
    graph = build_graph(llm=llm, tools_by_name={}, customer_fetcher=fetch_customer)
    await graph.ainvoke(
        {"messages": [HumanMessage(content="Chào")], "turn_id": "t-anon", "guard_retries": 0},
        config={"configurable": {"thread_id": "th-anon"}, "recursion_limit": 10},
    )
    assert "KHÁCH HÀNG ĐÃ ĐĂNG NHẬP" not in llm.system_prompts[0]


async def test_chat_stream_passes_logged_in_customer_to_graph(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(auth_core, "_secret", lambda: b"chat-test-secret")
    seen_configs: list[dict[str, Any]] = []
    saved: list[dict[str, Any]] = []

    class _FakeGraph:
        async def astream(self, turn_input: Any, config: dict[str, Any], stream_mode: str):
            seen_configs.append(config)
            yield {
                "guardrail": {
                    "guard_result": {"passed": True, "violations": [], "final": True},
                    "messages": [AIMessage(content="Dạ em chào anh/chị ạ.")],
                }
            }

    async def _fake_save(**kwargs: Any) -> None:
        saved.append(kwargs)

    monkeypatch.setattr("app.api.chat.get_graph", lambda: _FakeGraph())
    monkeypatch.setattr("app.api.chat.save_chat_turn", _fake_save)

    pwd_hash = "scrypt$16384$8$1$c2FsdA$ZGlnZXN0"

    class _Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc: object) -> bool:
            return False

        async def get(self, model: Any, key: int) -> Any:
            return SimpleNamespace(id=5, password_hash=pwd_hash) if key == 5 else None

    monkeypatch.setattr("app.services.account_store.ReadSessionLocal", _Session)
    token = auth_core.issue_token(5, pwd_hash)
    # Token cấp cho mật khẩu cũ (đã đổi) không còn được nhận là khách đăng nhập.
    stale_token = auth_core.issue_token(5, "scrypt$16384$8$1$c2FsdA$Y3U")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        for headers in (
            {"Authorization": f"Bearer {token}"},
            {"Authorization": "Bearer hong"},
            {"Authorization": f"Bearer {stale_token}"},
        ):
            resp = await client.post(
                "/api/chat/stream",
                json={"session_id": "sess-ctx", "message": "Chào"},
                headers=headers,
            )
            assert resp.status_code == 200

    assert seen_configs[0]["configurable"]["customer_id"] == 5
    assert saved[0]["customer_id"] == 5
    # Token sai bị bỏ qua: vẫn chat như khách vãng lai, không gắn hồ sơ của ai.
    assert seen_configs[1]["configurable"].get("customer_id") is None
    assert saved[1]["customer_id"] is None
    assert seen_configs[2]["configurable"].get("customer_id") is None
