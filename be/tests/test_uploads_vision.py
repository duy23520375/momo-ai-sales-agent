from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from PIL import Image
from pydantic import ValidationError

from app.agent import llm as llm_module
from app.agent.graph import build_graph
from app.agent.llm import MockLLM, get_vision_llm
from app.config import settings
from app.main import app
from app.models import ChatMessage, ChatSession
from app.schemas import ChatRequest
from app.services.session_store import load_session_history, persist_chat_turn_in_session
from app.services.upload_store import MAX_UPLOAD_BYTES


def _make_image_bytes(format_name: str, size: tuple[int, int] = (8, 8)) -> bytes:
    with BytesIO() as buffer, Image.new("RGB", size, "white") as image:
        image.save(buffer, format=format_name)
        return buffer.getvalue()


_PNG_BYTES = _make_image_bytes("PNG")
_JPEG_BYTES = _make_image_bytes("JPEG")
_WEBP_BYTES = _make_image_bytes("WEBP")


@pytest.mark.parametrize(
    ("filename", "payload", "content_type", "expected_mime"),
    [
        ("photo.png", _PNG_BYTES, "image/png", "image/png"),
        ("photo.jpg", _JPEG_BYTES, "image/jpeg", "image/jpeg"),
        ("photo.webp", _WEBP_BYTES, "image/webp", "image/webp"),
    ],
)
async def test_upload_and_fetch_valid_images(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    filename: str,
    payload: bytes,
    content_type: str,
    expected_mime: str,
):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        up = await client.post(
            "/api/uploads",
            files={"file": (filename, payload, content_type)},
        )
        assert up.status_code == 200
        body = up.json()
        assert body["ok"] is True
        assert body["image_ref"].startswith("img_")
        assert len(body["image_ref"]) == 28
        assert body["mime_type"] == expected_mime
        assert body["size_bytes"] == len(payload)
        assert body["url"] == f"/api/uploads/{body['image_ref']}"

        fetched = await client.get(body["url"])
        assert fetched.status_code == 200
        assert fetched.headers["content-type"].startswith(expected_mime)
        assert fetched.headers["x-content-type-options"] == "nosniff"
        assert fetched.content == payload


async def test_upload_storage_failure_returns_clear_503_not_bare_500(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    # Thư mục upload không ghi được (vd container chạy uid=1000 trên thư mục của root):
    # đường dẫn đi xuyên qua một FILE nên mkdir chắc chắn ném OSError trên mọi hệ điều hành.
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    monkeypatch.setattr(settings, "upload_dir", str(blocker / "uploads"))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        up = await client.post(
            "/api/uploads", files={"file": ("photo.png", _PNG_BYTES, "image/png")}
        )
    assert up.status_code == 503
    assert "lưu ảnh" in up.json()["detail"]
    assert any("UPLOAD_DIR" in rec.getMessage() for rec in caplog.records)


async def test_upload_rejects_empty_fake_mime_and_oversize(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        empty_resp = await client.post(
            "/api/uploads",
            files={"file": ("empty.png", b"", "image/png")},
        )
        assert empty_resp.status_code == 400

        fake_png = await client.post(
            "/api/uploads",
            files={"file": ("evil.png", b"<html><script>alert(1)</script></html>", "image/png")},
        )
        assert fake_png.status_code == 415

        mismatch = await client.post(
            "/api/uploads",
            files={"file": ("trick.jpg", _PNG_BYTES, "image/jpeg")},
        )
        assert mismatch.status_code == 415

        oversize = await client.post(
            "/api/uploads",
            files={"file": ("huge.png", _PNG_BYTES + b"a" * MAX_UPLOAD_BYTES, "image/png")},
        )
        assert oversize.status_code == 413


@pytest.mark.parametrize(
    ("filename", "payload", "content_type"),
    [
        ("photo.png", _PNG_BYTES[:8], "image/png"),
        ("photo.png", _PNG_BYTES[:24], "image/png"),
        ("photo.png", _PNG_BYTES[:33] + _PNG_BYTES[-12:-4], "image/png"),
        ("photo.png", _PNG_BYTES[:-1] + b"\x00", "image/png"),
        ("photo.jpg", _JPEG_BYTES[:-2], "image/jpeg"),
        ("photo.webp", _WEBP_BYTES[:-8], "image/webp"),
    ],
    ids=[
        "png-signature-only",
        "png-header-only",
        "png-missing-image-data-with-end-chunk",
        "png-wrong-end-crc",
        "jpeg-truncated",
        "webp-truncated",
    ],
)
async def test_upload_rejects_corrupt_image_before_storing_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    filename: str,
    payload: bytes,
    content_type: str,
):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/uploads",
            files={"file": (filename, payload, content_type)},
        )

    assert response.status_code == 415
    assert "image_ref" not in response.json()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("missing_crc_bytes", [1, 2, 3, 4])
async def test_upload_repairs_missing_png_end_crc(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    missing_crc_bytes: int,
):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    original = Path(__file__).resolve().parents[1] / "data/test_images/desk_setup_sample.png"
    complete_png = original.read_bytes()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        uploaded = await client.post(
            "/api/uploads",
            files={"file": ("desk.png", complete_png[:-missing_crc_bytes], "image/png")},
        )
        assert uploaded.status_code == 200
        result = uploaded.json()
        assert result["size_bytes"] == len(complete_png)

        fetched = await client.get(result["url"])
        assert fetched.status_code == 200
        assert fetched.content == complete_png


async def test_upload_rechecks_size_after_png_repair(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    incoming = _PNG_BYTES[:-4]
    monkeypatch.setattr("app.services.upload_store.MAX_UPLOAD_BYTES", len(incoming))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/uploads",
            files={"file": ("photo.png", incoming, "image/png")},
        )

    assert response.status_code == 413
    assert list(tmp_path.iterdir()) == []


async def test_upload_rejects_image_over_pixel_limit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    payload = _make_image_bytes("PNG", size=(5001, 5000))
    assert len(payload) < MAX_UPLOAD_BYTES
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/api/uploads",
            files={"file": ("large.png", payload, "image/png")},
        )

    assert response.status_code == 413
    assert list(tmp_path.iterdir()) == []


async def test_get_upload_allows_whitelisted_samples_and_blocks_traversal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        ok_sample = await client.get("/api/uploads/sample:b2b_shopping_list.png")
        assert ok_sample.status_code == 200
        assert ok_sample.headers["content-type"].startswith("image/png")
        assert ok_sample.headers["x-content-type-options"] == "nosniff"

        ok_bill = await client.get("/api/uploads/sample:bill_valid_DH0005.png")
        assert ok_bill.status_code == 200

        assert (await client.get("/api/uploads/sample:../products.json")).status_code == 404
        assert (await client.get("/api/uploads/..%2Fproducts.json")).status_code == 404
        assert (await client.get("/api/uploads/img_nonexistent")).status_code == 404


def test_chat_request_requires_message_or_image_ref():
    with pytest.raises(ValidationError):
        ChatRequest(session_id="s1", message="   ", image_ref=None)

    req_img_only = ChatRequest(
        session_id="s1",
        message="   ",
        image_ref="sample:desk_setup_sample.png",
    )
    assert req_img_only.image_ref == "sample:desk_setup_sample.png"


@pytest.mark.parametrize("image_source", ["sample", "uploaded", "repaired"])
async def test_stream_chat_with_image_ref_mock_and_missing_ref(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    image_source: str,
):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    monkeypatch.setattr(settings, "llm_mode", "mock")

    saved_calls: list[dict[str, Any]] = []

    @tool
    async def search_products(query: str) -> dict[str, Any]:
        """Mock search."""
        item = {
            "sku": "KB-001",
            "name": "Bàn phím cơ KeyFlow K2 Pro",
            "price": 1_890_000,
            "stock": 18,
            "image_url": None,
            "related": [],
        }
        return {"ok": True, "items": [item], "artifact": {"type": "products", "items": [item]}}

    test_graph = build_graph(llm=MockLLM(), tools_by_name={"search_products": search_products})

    async def _fake_save(**kwargs: Any) -> None:
        saved_calls.append(kwargs)

    monkeypatch.setattr("app.api.chat.get_graph", lambda: test_graph)
    monkeypatch.setattr("app.api.chat.save_chat_turn", _fake_save)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        missing = await client.post(
            "/api/chat/stream",
            json={"session_id": "s-vis-404", "message": "xem giúp mình", "image_ref": "img_bad"},
        )
        assert missing.status_code == 404

        image_ref = "sample:b2b_shopping_list.png"
        if image_source != "sample":
            payload = _PNG_BYTES[:-4] if image_source == "repaired" else _PNG_BYTES
            uploaded = await client.post(
                "/api/uploads",
                files={"file": ("photo.png", payload, "image/png")},
            )
            assert uploaded.status_code == 200
            image_ref = uploaded.json()["image_ref"]

        ok_resp = await client.post(
            "/api/chat/stream",
            json={
                "session_id": "s-vis-1",
                "message": "",
                "image_ref": image_ref,
            },
        )
        assert ok_resp.status_code == 200
        assert "event: tool_start" in ok_resp.text
        assert "[MOCK][VISION]" in ok_resp.text
        assert "KB-001" in ok_resp.text
        assert "event: done" in ok_resp.text

    assert len(saved_calls) == 1
    assert saved_calls[0]["user_image_ref"] == image_ref
    assert saved_calls[0]["user_text"] == "Nhờ shop xem giúp mình ảnh đính kèm này ạ."


async def test_session_history_persists_user_image_ref_without_base64():
    class _Tx:
        async def __aenter__(self) -> "_Tx":
            return self

        async def __aexit__(self, *args: Any) -> bool:
            return False

    class _Res:
        def __init__(self, vals: list[Any]) -> None:
            self._vals = vals

        def scalars(self) -> Any:
            vals = self._vals

            class _Sc:
                def first(self) -> Any:
                    return vals[0] if vals else None

                def all(self) -> list[Any]:
                    return list(vals)

            return _Sc()

    class _FakeDb:
        def __init__(self) -> None:
            self.sessions: dict[str, ChatSession] = {}
            self.messages: list[ChatMessage] = []
            self._next_id = 1

        def begin(self) -> _Tx:
            return _Tx()

        def add(self, obj: Any) -> None:
            now = datetime.now(UTC)
            if isinstance(obj, ChatSession):
                obj.created_at = now
                obj.updated_at = now
                self.sessions[obj.id] = obj
            elif isinstance(obj, ChatMessage):
                obj.id = self._next_id
                self._next_id += 1
                obj.created_at = now
                self.messages.append(obj)

        async def flush(self) -> None:
            return None

        async def execute(self, stmt: Any) -> _Res:
            compiled = stmt.compile()
            sql = str(compiled)
            params = compiled.params
            if "FROM chat_sessions" in sql:
                sid = next((v for k, v in params.items() if k.startswith("id_")), None)
                found = self.sessions.get(sid) if isinstance(sid, str) else None
                return _Res([found] if found else [])
            if "FROM chat_messages" in sql:
                sid = next((v for k, v in params.items() if k.startswith("session_id_")), None)
                return _Res([m for m in self.messages if m.session_id == sid])
            return _Res([])

    db = _FakeDb()
    await persist_chat_turn_in_session(
        db,  # type: ignore[arg-type]
        session_id="sess-img-1",
        turn_id="t1",
        user_text="Xem ảnh giúp mình",
        assistant_text="Dạ em đã xem ảnh ạ.",
        latency_ms=120,
        tool_calls=[],
        guardrail={"passed": True, "violations": [], "retried": False},
        artifacts=[],
        user_image_ref="sample:desk_setup_sample.png",
    )
    history = await load_session_history(db, "sess-img-1")  # type: ignore[arg-type]
    assert history["exists"] is True
    user_msg = history["messages"][0]
    assert user_msg["image_ref"] == "sample:desk_setup_sample.png"
    assert user_msg["image_url"] == "/api/uploads/sample:desk_setup_sample.png"
    assert "data:image/" not in db.messages[0].content


async def test_graph_routes_image_turns_to_vision_and_strips_old_images():
    text_calls: list[list[Any]] = []
    vision_calls: list[list[Any]] = []

    class _FakeTextLLM:
        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            text_calls.append(messages)
            return AIMessage(content="Dạ em hỗ trợ bằng model văn bản cho câu hỏi tiếp theo ạ.")

    class _FakeVisionLLM:
        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            vision_calls.append(messages)
            last = messages[-1]
            if isinstance(last, HumanMessage):
                return AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "search_products", "args": {"query": "KB-001"}, "id": "vis-tc-1"}
                    ],
                )
            return AIMessage(content="Qua ảnh đính kèm, em gợi ý mẫu Bàn phím (KB-001) ạ.")

    @tool
    async def search_products(query: str) -> dict[str, Any]:
        """Mock catalog search."""
        item = {"sku": "KB-001", "name": "Bàn phím", "price": 1_890_000, "stock": 5, "related": []}
        return {"ok": True, "items": [item], "artifact": {"type": "products", "items": [item]}}

    graph = build_graph(
        llm=_FakeTextLLM(),
        vision_llm=_FakeVisionLLM(),
        tools_by_name={"search_products": search_products},
    )
    cfg = {"configurable": {"thread_id": "thread-vision-route"}, "recursion_limit": 25}

    turn1 = await graph.ainvoke(
        {
            "messages": [
                HumanMessage(
                    content=(
                        "Xem ảnh danh sách\n[ĐÍNH KÈM ẢNH: image_ref=sample:b2b_shopping_list.png]"
                    ),
                    additional_kwargs={"image_ref": "sample:b2b_shopping_list.png"},
                )
            ],
            "turn_id": "t-vis-1",
            "guard_retries": 0,
        },
        config=cfg,
    )
    assert "KB-001" in turn1["messages"][-1].content
    assert len(vision_calls) == 2  # agent -> tools -> agent both routed to vision_llm
    assert len(text_calls) == 0
    first_human_sent = vision_calls[0][1]
    assert isinstance(first_human_sent.content, list)
    assert any(
        isinstance(part, dict)
        and part.get("type") == "image_url"
        and str(part["image_url"]["url"]).startswith("data:image/png;base64,")
        for part in first_human_sent.content
    )

    turn2 = await graph.ainvoke(
        {
            "messages": [HumanMessage(content="Cảm ơn em, shop mở cửa tới mấy giờ?")],
            "turn_id": "t-vis-2",
            "guard_retries": 0,
        },
        config=cfg,
    )
    assert "văn bản" in turn2["messages"][-1].content
    assert len(text_calls) == 1
    for msg in text_calls[0]:
        if isinstance(msg, HumanMessage):
            assert not isinstance(msg.content, list)


def test_get_vision_llm_priority_and_fallback(monkeypatch: pytest.MonkeyPatch):
    @tool
    async def dummy_tool(x: str) -> dict[str, Any]:
        """Dummy tool."""
        return {"ok": True, "x": x}

    monkeypatch.setattr(settings, "llm_mode", "mock")
    assert isinstance(get_vision_llm([dummy_tool]), MockLLM)

    created: list[tuple[str, str]] = []

    class _FakeRunnable:
        def __init__(self, kind: str, model: str) -> None:
            self.kind = kind
            self.model = model
            self.fallbacks: list[Any] = []

        def bind_tools(self, tools: list[Any]) -> "_FakeRunnable":
            return self

        def with_fallbacks(self, fallbacks: list[Any]) -> "_FakeRunnable":
            self.fallbacks = list(fallbacks)
            return self

    def _fake_gemini(**kwargs: Any) -> _FakeRunnable:
        created.append(("gemini", kwargs["model"]))
        return _FakeRunnable("gemini", kwargs["model"])

    def _fake_openai(**kwargs: Any) -> _FakeRunnable:
        created.append(("glm", kwargs["model"]))
        return _FakeRunnable("glm", kwargs["model"])

    monkeypatch.setattr(llm_module, "ChatGoogleGenerativeAI", _fake_gemini)
    monkeypatch.setattr(llm_module, "ChatOpenAI", _fake_openai)
    monkeypatch.setattr(settings, "llm_mode", "auto")
    monkeypatch.setattr(settings, "google_api_key", "AIza-fake")
    monkeypatch.setattr(settings, "glm_api_key", "glm-fake")
    monkeypatch.setattr(settings, "glm_vision_model", "")

    vision_chain = get_vision_llm([dummy_tool])
    assert vision_chain.kind == "glm"
    assert vision_chain.model == settings.glm_model
    assert [fb.model for fb in vision_chain.fallbacks] == [settings.gemini_model, "glm-4.6v"]
    assert created[0] == ("glm", settings.glm_model)
    assert created[1] == ("gemini", settings.gemini_model)
    assert created[2] == ("glm", "glm-4.6v")

    monkeypatch.setattr(settings, "glm_vision_model", "glm-4.6v")
    override_chain = get_vision_llm([dummy_tool])
    assert override_chain.model == "glm-4.6v"
    assert [fb.model for fb in override_chain.fallbacks] == [settings.gemini_model]

    # Model dự phòng cuối cấu hình được (GLM_VISION_BACKUP_MODEL), không thêm trùng model chính.
    monkeypatch.setattr(settings, "glm_vision_model", "")
    monkeypatch.setattr(settings, "glm_vision_backup_model", "glm-5.4")
    backup_chain = get_vision_llm([dummy_tool])
    assert [fb.model for fb in backup_chain.fallbacks] == [settings.gemini_model, "glm-5.4"]
    monkeypatch.setattr(settings, "glm_vision_model", "glm-5.4")
    same_chain = get_vision_llm([dummy_tool])
    assert same_chain.model == "glm-5.4"
    assert [fb.model for fb in same_chain.fallbacks] == [settings.gemini_model]

    monkeypatch.setattr(settings, "glm_api_key", "")
    gemini_only = get_vision_llm([dummy_tool])
    assert gemini_only.kind == "gemini"


async def test_graph_graceful_live_error_never_returns_mock_prefix():
    class _OverloadedVisionLLM:
        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            raise RuntimeError("Error code: 429 - overloaded")

    graph = build_graph(
        llm=_OverloadedVisionLLM(),
        vision_llm=_OverloadedVisionLLM(),
        tools_by_name={},
        graceful_live_error=True,
    )
    out = await graph.ainvoke(
        {
            "messages": [
                HumanMessage(
                    content="Xem ảnh này\n[ĐÍNH KÈM ẢNH: image_ref=sample:b2b_shopping_list.png]",
                    additional_kwargs={"image_ref": "sample:b2b_shopping_list.png"},
                )
            ],
            "turn_id": "t-live-429",
            "guard_retries": 0,
        },
        config={"configurable": {"thread_id": "thread-live-429"}, "recursion_limit": 25},
    )
    reply = out["messages"][-1].content
    assert "[MOCK]" not in reply
    assert "quá tải" in reply


def test_image_turn_gets_inline_tool_hint_without_touching_history() -> None:
    from app.agent.graph import _prepare_prompt_messages

    old = HumanMessage(content="Ảnh cũ\n[ĐÍNH KÈM ẢNH: image_ref=sample:desk_setup_sample.png]",
                       additional_kwargs={"image_ref": "sample:desk_setup_sample.png"})
    current = HumanMessage(
        content="Nhờ shop xem giúp mình ảnh đính kèm này ạ.\n"
        "[ĐÍNH KÈM ẢNH: image_ref=sample:desk_setup_sample.png]",
        additional_kwargs={"image_ref": "sample:desk_setup_sample.png"},
    )
    prepared, use_vision = _prepare_prompt_messages([old, AIMessage(content="Dạ"), current])

    assert use_vision
    blocks = prepared[-1].content
    assert [b["type"] for b in blocks] == ["text", "image_url", "text"]
    hint = blocks[2]["text"]
    for tool_name in ("search_products", "verify_payment_receipt"):
        assert tool_name in hint
    # Lượt cũ không bị gắn nhắc và tin nhắn gốc trong state không bị sửa.
    assert "search_products" not in str(prepared[0].content)
    assert isinstance(current.content, str)
