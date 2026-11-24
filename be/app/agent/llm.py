import json
from typing import Any
from uuid import uuid4

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI

from app.config import settings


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
            items = payload.get("items") or []
            if items:
                formatted = ", ".join(
                    f"{item.get('name')} ({item.get('sku')})"
                    for item in items
                    if item.get("name") and item.get("sku")
                )
                if formatted:
                    return AIMessage(content=f"[MOCK] Em tìm thấy: {formatted}")
            return AIMessage(
                content="[MOCK] Em chưa tìm thấy sản phẩm phù hợp trong kho hiện tại ạ."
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
        ).bind_tools(tools)
        candidates.append(gemini)

    if not candidates:
        return MockLLM()
    if len(candidates) == 1:
        return candidates[0]
    return candidates[0].with_fallbacks(candidates[1:])
