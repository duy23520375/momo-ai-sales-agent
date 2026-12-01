import json
import logging
import re
from typing import Any
from uuid import uuid4

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI

from app.config import settings

logger = logging.getLogger(__name__)

# GLM (đặc biệt glm-4.6v) thỉnh thoảng trả lời gọi tool dưới dạng chữ theo template gốc của nó
# thay vì `tool_calls` chuẩn OpenAI; thẻ mở `<tool_call>` có thể bị cắt mất.
_TEXT_TOOL_CALL_RE = re.compile(
    r"(?:<tool_call>\s*)?([A-Za-z_]\w*)\s*"
    r"((?:<arg_key>.*?</arg_key>\s*<arg_value>.*?</arg_value>\s*)*)</tool_call>",
    re.DOTALL,
)
_TEXT_TOOL_ARG_RE = re.compile(
    r"<arg_key>(.*?)</arg_key>\s*<arg_value>(.*?)</arg_value>", re.DOTALL
)
# Mảnh thẻ tool còn sót (thẻ mở/đóng lẻ) không bao giờ được gửi cho khách.
_TOOL_MARKUP_RE = re.compile(r"</?(?:tool_call|arg_key|arg_value)>")
_RECOVERY_FALLBACK_TEXT = (
    "Dạ em chưa xử lý được yêu cầu này, anh/chị mô tả thêm giúp em một chút nhé."
)


def _schema_types(prop: dict[str, Any]) -> set[str]:
    """Các kiểu JSON schema một đối số chấp nhận (gộp anyOf/oneOf, bỏ null)."""
    types: set[str] = set()
    declared = prop.get("type")
    if isinstance(declared, str):
        types.add(declared)
    elif isinstance(declared, list):
        types.update(t for t in declared if isinstance(t, str))
    for key in ("anyOf", "oneOf"):
        for option in prop.get(key) or []:
            if isinstance(option, dict):
                types |= _schema_types(option)
    if "$ref" in prop or "items" in prop:
        types.add("array" if "items" in prop else "object")
    types.discard("null")
    return types


def _schema_allows_null(prop: dict[str, Any] | None) -> bool:
    if not prop:
        return False
    declared = prop.get("type")
    if declared == "null" or (isinstance(declared, list) and "null" in declared):
        return True
    for key in ("anyOf", "oneOf"):
        for option in prop.get(key) or []:
            if isinstance(option, dict) and _schema_allows_null(option):
                return True
    return False


def _parse_text_tool_value(raw: str, prop: dict[str, Any] | None) -> Any:
    """Đổi giá trị chữ theo schema của đối số: chuỗi giữ nguyên (vd query "65", SĐT
    "0839070805"); số, bool, mảng, object mới parse JSON."""
    value = raw.strip()
    if value.lower() == "null" and _schema_allows_null(prop):
        return None
    types = _schema_types(prop) if prop else set()
    if not types or types == {"string"} or ("string" in types and value[:1] not in "[{"):
        return value
    if value.lower() == "null":
        return None
    try:
        return json.loads(value)
    except ValueError:
        return value


def _tool_arg_schemas(tool: Any) -> dict[str, dict[str, Any]]:
    args = getattr(tool, "args", None)
    return args if isinstance(args, dict) else {}


def recover_text_tool_calls(message: Any, tools: dict[str, Any]) -> Any:
    """Chuyển lời gọi tool bị LLM viết thành chữ về `tool_calls` thật (chỉ tool hợp lệ) và luôn
    gỡ mọi khối/thẻ tool (kể cả tool lạ) khỏi văn bản gửi khách."""
    if not isinstance(message, AIMessage) or message.tool_calls:
        return message
    text = _extract_text(message.content)
    if "</tool_call>" not in text and not _TOOL_MARKUP_RE.search(text):
        return message
    matches = [m for m in _TEXT_TOOL_CALL_RE.finditer(text) if m.group(1) in tools]
    calls = []
    for m in matches:
        schemas = _tool_arg_schemas(tools[m.group(1)])
        args = {}
        for key, val in _TEXT_TOOL_ARG_RE.findall(m.group(2)):
            name = key.strip()
            args[name] = _parse_text_tool_value(val, schemas.get(name))
        calls.append({
            "name": m.group(1), "args": args, "id": f"recovered-{uuid4().hex[:12]}",
            "type": "tool_call",
        })
    remaining = _TOOL_MARKUP_RE.sub("", _TEXT_TOOL_CALL_RE.sub("", text)).strip()
    if calls:
        logger.warning(
            "Recovered %d text-form tool call(s) from LLM output: %s",
            len(calls),
            ", ".join(c["name"] for c in calls),
        )
        return AIMessage(content=remaining, tool_calls=calls, id=message.id)
    logger.warning("Dropped text-form tool markup with no valid tool from LLM output.")
    return AIMessage(content=remaining or _RECOVERY_FALLBACK_TEXT, id=message.id)


# Model vision yếu (vd glm-4.6v) dễ bỏ qua quy tắc nằm sâu trong system prompt dài; nhắc ngắn
# ngay cạnh ảnh của lượt hiện tại. Chỉ ghép khi gửi LLM, không lưu vào lịch sử hội thoại.
VISION_TURN_HINT = (
    "[HƯỚNG DẪN NỘI BỘ – không nhắc lại cho khách] Xác định loại ảnh và gọi tool TRƯỚC khi trả "
    "lời: biên lai chuyển khoản → `verify_payment_receipt`; danh sách mua sắm → "
    "`search_products` rồi `calculate_quote`; góc bàn/setup làm việc, thiết bị, dây cáp, củ sạc "
    "→ `search_products` với từ khóa các món nên nâng cấp (kể cả khi khách không nói nhu cầu); "
    "thiết bị đã mua bị lỗi → `search_faq`; ảnh hoàn toàn không liên quan công nghệ → chỉ mô tả "
    "ngắn và hỏi nhu cầu."
)


IMAGE_TAG_RE = re.compile(r"\n?\[ĐÍNH KÈM ẢNH:\s*image_ref=([^\]]+)\]")
_IMAGE_DH_RE = re.compile(r"DH[-_]?(\d+)", re.IGNORECASE)
_RECEIPT_KEYWORDS = ("bill", "biên lai", "chuyển khoản", "thanh toán", "receipt")


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    return str(content)


def has_image_content(msg: BaseMessage) -> bool:
    """Kiểm tra message có chứa block ảnh multimodal hoặc metadata image_ref hay không."""
    content = getattr(msg, "content", None)
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get("type") in {"image_url", "image", "media"}:
                return True
    extra = getattr(msg, "additional_kwargs", None)
    if isinstance(extra, dict) and str(extra.get("image_ref") or "").strip():
        return True
    return bool(IMAGE_TAG_RE.search(_extract_text(content)))


def _active_turn_has_image(messages: list[BaseMessage]) -> bool:
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            if _extract_text(msg.content).startswith("[HỆ THỐNG"):
                continue
            return has_image_content(msg)
    return False


def _extract_order_code(text: str, image_ref: str) -> str | None:
    match = _IMAGE_DH_RE.search(text) or _IMAGE_DH_RE.search(image_ref)
    if not match:
        return None
    digits = match.group(1)
    if len(digits) <= 4:
        return f"DH-{int(digits):04d}"
    return f"DH-{digits}"


class MockLLM:
    """Deterministic mock LLM for E2E verification without external API keys."""

    async def ainvoke(self, messages: list[BaseMessage]) -> AIMessage:
        if not messages:
            return AIMessage(content="[MOCK] Xin chào anh/chị, em có thể hỗ trợ gì hôm nay ạ?")

        last = messages[-1]
        if isinstance(last, HumanMessage):
            text = _extract_text(last.content)
            if text.startswith("[HỆ THỐNG KIỂM DUYỆT]"):
                return AIMessage(
                    content="[MOCK] Dạ em đang kiểm tra lại thông tin chính xác từ kho ạ."
                )

            if has_image_content(last):
                ref_match = IMAGE_TAG_RE.search(text)
                extra = getattr(last, "additional_kwargs", None) or {}
                img_ref = str(
                    extra.get("image_ref")
                    or (ref_match.group(1).strip() if ref_match else "uploaded")
                )
                clean_text = IMAGE_TAG_RE.sub("", text.replace(VISION_TURN_HINT, "")).strip()
                lower_hint = f"{clean_text} {img_ref}".lower()
                if any(kw in lower_hint for kw in _RECEIPT_KEYWORDS):
                    order_code = _extract_order_code(clean_text, img_ref)
                    if order_code:
                        return AIMessage(
                            content="",
                            tool_calls=[
                                {
                                    "name": "verify_payment_receipt",
                                    "args": {"order_code": order_code, "image_ref": img_ref},
                                    "id": f"mock-{uuid4().hex[:8]}",
                                }
                            ],
                        )
                    return AIMessage(
                        content=(
                            "[MOCK][VISION] Dạ em đã nhận được ảnh biên lai chuyển khoản. "
                            "Anh/chị cho em xin mã đơn hàng (ví dụ DH-0005) để em đối chiếu ạ."
                        )
                    )

                default_prompt = "Nhờ shop xem giúp mình ảnh đính kèm này ạ."
                query = (
                    clean_text
                    if clean_text and clean_text != default_prompt
                    else "bàn phím cơ chuột hub USB-C giá đỡ"
                )
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "search_products",
                            "args": {"query": query},
                            "id": f"mock-{uuid4().hex[:8]}",
                        }
                    ],
                )

            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "search_products",
                        "args": {"query": text},
                        "id": f"mock-{uuid4().hex[:8]}",
                    }
                ],
            )

        if isinstance(last, ToolMessage):
            try:
                payload = json.loads(_extract_text(last.content))
            except Exception:
                payload = {}

            is_vision = _active_turn_has_image(messages)
            tool_name = str(getattr(last, "name", "") or "")
            if tool_name == "verify_payment_receipt":
                msg_detail = str(
                    payload.get("message")
                    or payload.get("error")
                    or f"Đã kiểm tra biên lai cho đơn {payload.get('order_code', '')}."
                )
                return AIMessage(content=f"[MOCK][VISION] {msg_detail}")

            items = payload.get("items") or []
            if items:
                formatted = ", ".join(
                    f"{item.get('name')} ({item.get('sku')})"
                    for item in items
                    if item.get("name") and item.get("sku")
                )
                if formatted:
                    prefix = (
                        "[MOCK][VISION] Qua ảnh đính kèm, em tìm thấy: "
                        if is_vision
                        else "[MOCK] Em tìm thấy: "
                    )
                    return AIMessage(content=f"{prefix}{formatted}")
            prefix = "[MOCK][VISION] " if is_vision else "[MOCK] "
            return AIMessage(
                content=f"{prefix}Em chưa tìm thấy sản phẩm phù hợp trong kho hiện tại ạ."
            )

        return AIMessage(content="[MOCK] Em sẵn sàng hỗ trợ anh/chị tư vấn và đặt hàng ạ.")


def get_llm(tools: list[Any]) -> Any:
    if settings.llm_mode_effective == "mock":
        return MockLLM()

    candidates: list[Any] = []
    if settings.glm_api_key.strip():
        glm = ChatOpenAI(
            model=settings.glm_model,
            api_key=settings.glm_api_key,
            base_url=settings.glm_base_url,
            temperature=0.2,
            timeout=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
            extra_body={
                "thinking": {"type": "enabled" if settings.glm_thinking else "disabled"}
            },
        ).bind_tools(tools)
        candidates.append(glm)

    if settings.google_api_key.strip():
        gemini = ChatGoogleGenerativeAI(
            model=settings.gemini_model,
            google_api_key=settings.google_api_key,
            temperature=0.2,
            timeout=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
        ).bind_tools(tools)
        candidates.append(gemini)

    if not candidates:
        return MockLLM()
    if len(candidates) == 1:
        return candidates[0]
    return candidates[0].with_fallbacks(candidates[1:])


def _build_vision_candidates(
    *,
    tools: list[Any] | None = None,
    temperature: float = 0.2,
    disable_thinking: bool = False,
) -> list[Any]:
    candidates: list[Any] = []
    primary_glm_vision = settings.glm_vision_model.strip() or settings.glm_model
    thinking_enabled = False if disable_thinking else settings.glm_thinking
    if settings.glm_api_key.strip():
        glm_primary = ChatOpenAI(
            model=primary_glm_vision,
            api_key=settings.glm_api_key,
            base_url=settings.glm_base_url,
            temperature=temperature,
            timeout=settings.vision_timeout_seconds,
            max_retries=settings.llm_max_retries,
            extra_body={"thinking": {"type": "enabled" if thinking_enabled else "disabled"}},
        )
        candidates.append(glm_primary.bind_tools(tools) if tools is not None else glm_primary)

    if settings.google_api_key.strip():
        gemini = ChatGoogleGenerativeAI(
            model=settings.gemini_model,
            google_api_key=settings.google_api_key,
            temperature=temperature,
            timeout=settings.vision_timeout_seconds,
            max_retries=settings.llm_max_retries,
        )
        candidates.append(gemini.bind_tools(tools) if tools is not None else gemini)

    backup_glm_vision = settings.glm_vision_backup_model.strip()
    use_backup = bool(backup_glm_vision) and backup_glm_vision != primary_glm_vision
    if settings.glm_api_key.strip() and use_backup:
        glm_backup = ChatOpenAI(
            model=backup_glm_vision,
            api_key=settings.glm_api_key,
            base_url=settings.glm_base_url,
            temperature=temperature,
            timeout=settings.vision_timeout_seconds,
            max_retries=settings.llm_max_retries,
            extra_body={"thinking": {"type": "disabled"}},
        )
        candidates.append(glm_backup.bind_tools(tools) if tools is not None else glm_backup)

    return candidates


def get_receipt_ocr_llm() -> Any | None:
    """Chuỗi Vision LLM trích xuất JSON biên lai (không gắn tool, temperature=0)."""
    if settings.llm_mode_effective == "mock":
        return None
    candidates = _build_vision_candidates(tools=None, temperature=0.0, disable_thinking=True)
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    return candidates[0].with_fallbacks(candidates[1:])


def get_vision_llm(tools: list[Any]) -> Any:
    """Ưu tiên glm-5.3-flash đa phương thức; dự phòng Gemini Vision và glm-4.6v."""
    if settings.llm_mode_effective == "mock":
        return MockLLM()
    candidates = _build_vision_candidates(tools=tools, temperature=0.2, disable_thinking=False)
    if not candidates:
        return MockLLM()
    if len(candidates) == 1:
        return candidates[0]
    return candidates[0].with_fallbacks(candidates[1:])
