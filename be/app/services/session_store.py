from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.models import ChatMessage, ChatSession, Customer


def _normalize_tool_chips(
    raw_tools: Any,
    raw_tool_calls: Any,
) -> list[dict[str, Any]]:
    if isinstance(raw_tools, list) and raw_tools:
        return [
            {
                "name": str(item.get("name", "")),
                "status": str(item.get("status", "done")),
                "summary": item.get("summary"),
            }
            for item in raw_tools
            if isinstance(item, dict)
        ]
    if isinstance(raw_tool_calls, list):
        return [
            {
                "name": str(tc.get("name", "")),
                "status": "done" if tc.get("ok", True) else "error",
                "summary": tc.get("summary"),
            }
            for tc in raw_tool_calls
            if isinstance(tc, dict)
        ]
    return []


def build_assistant_trace(
    *,
    turn_id: str,
    latency_ms: int,
    tool_calls: list[dict[str, Any]],
    guardrail: dict[str, Any] | None,
    artifacts: list[dict[str, Any]],
) -> dict[str, Any]:
    """Đóng gói metadata trace cho một lượt trả lời của Agent."""
    tools = [
        {
            "name": str(tc.get("name", "")),
            "status": "done" if tc.get("ok", True) else "error",
            "summary": tc.get("summary"),
        }
        for tc in tool_calls
    ]
    return {
        "turn_id": turn_id,
        "latency_ms": max(0, int(latency_ms)),
        "tool_calls": list(tool_calls),
        "tools": tools,
        "guardrail": guardrail,
        "artifacts": list(artifacts),
    }


def serialize_chat_message(msg: Any) -> dict[str, Any]:
    """Chuyển đổi bản ghi ChatMessage sang định dạng JSON trả về cho Frontend."""
    role = str(getattr(msg, "role", "assistant"))
    trace = dict(getattr(msg, "trace", None) or {})
    created_at_val = getattr(msg, "created_at", None)
    created_at = (
        created_at_val.isoformat()
        if created_at_val is not None
        else datetime.now(UTC).isoformat()
    )

    if role == "user":
        raw_image_ref = trace.get("image_ref")
        image_ref = (
            str(raw_image_ref).strip()
            if isinstance(raw_image_ref, str) and raw_image_ref.strip()
            else None
        )
        image_url = f"/api/uploads/{image_ref}" if image_ref else None
        tools: list[dict[str, Any]] = []
        guardrail: dict[str, Any] | None = None
        artifacts: list[dict[str, Any]] = []
        latency_ms: int | None = None
    else:
        image_ref = None
        image_url = None
        tools = _normalize_tool_chips(trace.get("tools"), trace.get("tool_calls"))
        raw_guard = trace.get("guardrail")
        guardrail = dict(raw_guard) if isinstance(raw_guard, dict) else None
        raw_artifacts = trace.get("artifacts")
        artifacts = list(raw_artifacts) if isinstance(raw_artifacts, list) else []
        raw_latency = trace.get("latency_ms")
        latency_ms = (
            int(raw_latency)
            if isinstance(raw_latency, int) and not isinstance(raw_latency, bool)
            else None
        )

    return {
        "id": f"msg-{getattr(msg, 'id', 0)}",
        "role": role,
        "text": str(getattr(msg, "content", "")),
        "image_ref": image_ref,
        "image_url": image_url,
        "tools": tools,
        "guardrail": guardrail,
        "artifacts": artifacts,
        "latency_ms": latency_ms,
        "created_at": created_at,
    }


async def persist_chat_turn_in_session(
    session: AsyncSession,
    *,
    session_id: str,
    turn_id: str,
    user_text: str,
    assistant_text: str,
    latency_ms: int,
    tool_calls: list[dict[str, Any]],
    guardrail: dict[str, Any] | None,
    artifacts: list[dict[str, Any]],
    user_image_ref: str | None = None,
    stage: str | None = None,
    slots: dict[str, Any] | None = None,
    customer_id: int | None = None,
) -> None:
    """Upsert chat_sessions và lưu cặp message user/assistant + trace vào chat_messages."""
    clean_session_id = session_id.strip()
    trace = build_assistant_trace(
        turn_id=turn_id,
        latency_ms=latency_ms,
        tool_calls=tool_calls,
        guardrail=guardrail,
        artifacts=artifacts,
    )

    async with session.begin():
        valid_customer_id: int | None = None
        if customer_id is not None:
            valid_customer_id = (
                await session.execute(
                    select(Customer.id).where(Customer.id == customer_id).limit(1)
                )
            ).scalars().first()

        chat_session = (
            await session.execute(
                select(ChatSession).where(ChatSession.id == clean_session_id).limit(1)
            )
        ).scalars().first()

        if chat_session is None:
            chat_session = ChatSession(
                id=clean_session_id,
                customer_id=valid_customer_id,
                stage=stage or "consult",
                cart=[],
                slots=dict(slots or {}),
            )
            session.add(chat_session)
            await session.flush()
        else:
            if stage:
                chat_session.stage = stage
            if slots:
                chat_session.slots = {**dict(chat_session.slots or {}), **slots}
            if valid_customer_id is not None:
                chat_session.customer_id = valid_customer_id
            chat_session.updated_at = datetime.now(UTC)

        clean_image_ref = (user_image_ref or "").strip() or None
        user_trace: dict[str, Any] = {"turn_id": turn_id}
        if clean_image_ref is not None:
            user_trace["image_ref"] = clean_image_ref

        user_msg = ChatMessage(
            session_id=clean_session_id,
            role="user",
            content=user_text,
            trace=user_trace,
        )
        assistant_msg = ChatMessage(
            session_id=clean_session_id,
            role="assistant",
            content=assistant_text,
            trace=trace,
        )
        session.add(user_msg)
        session.add(assistant_msg)
        await session.flush()


async def save_chat_turn(
    *,
    session_id: str,
    turn_id: str,
    user_text: str,
    assistant_text: str,
    latency_ms: int,
    tool_calls: list[dict[str, Any]],
    guardrail: dict[str, Any] | None,
    artifacts: list[dict[str, Any]],
    user_image_ref: str | None = None,
    stage: str | None = None,
    slots: dict[str, Any] | None = None,
    customer_id: int | None = None,
) -> None:
    """Mở AsyncSession và lưu một lượt hội thoại hoàn chỉnh xuống PostgreSQL."""
    async with SessionLocal() as session:
        await persist_chat_turn_in_session(
            session,
            session_id=session_id,
            turn_id=turn_id,
            user_text=user_text,
            assistant_text=assistant_text,
            latency_ms=latency_ms,
            tool_calls=tool_calls,
            guardrail=guardrail,
            artifacts=artifacts,
            user_image_ref=user_image_ref,
            stage=stage,
            slots=slots,
            customer_id=customer_id,
        )


async def load_session_history(session: AsyncSession, session_id: str) -> dict[str, Any]:
    """Tải trạng thái phiên và toàn bộ lịch sử tin nhắn đã lưu theo thứ tự thời gian."""
    clean_id = session_id.strip()
    chat_session = (
        await session.execute(select(ChatSession).where(ChatSession.id == clean_id).limit(1))
    ).scalars().first()
    rows = list(
        (
            await session.execute(
                select(ChatMessage)
                .where(ChatMessage.session_id == clean_id)
                .order_by(ChatMessage.id.asc())
            )
        )
        .scalars()
        .all()
    )

    if chat_session is None and not rows:
        return {
            "session_id": clean_id,
            "exists": False,
            "stage": "consult",
            "slots": {},
            "messages": [],
        }

    return {
        "session_id": clean_id,
        "exists": True,
        "stage": chat_session.stage if chat_session is not None else "consult",
        "slots": dict(chat_session.slots or {}) if chat_session is not None else {},
        "messages": [serialize_chat_message(row) for row in rows],
    }
