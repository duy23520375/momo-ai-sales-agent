"""Webhook nhận sự kiện "Chủ shop quyết định phiếu AP-xxxx" để áp dụng quyết định & nhắn khách.

Hỗ trợ cả 2 chế độ tích hợp bên ngoài (n8n, bot Zalo/Telegram của chủ shop, cổng nội bộ, job retry):
1. Truyền kèm `decision` (`approved` | `rejected`, tùy chọn `approved_discount_pct`,
   `reviewer_note`, `assign_order_code`): nếu phiếu còn chờ duyệt, hệ thống chốt phiếu + cập nhật
   tổng đơn / VietQR / tồn kho nguyên tử rồi để bot chủ động nhắn khách ngay.
2. Chỉ truyền `{"code": "AP-xxxx"}` (hoặc gọi lại cùng `decision`): đồng bộ gửi lời nhắn chủ động
   cho phiếu đã quyết định trong DB; gọi lặp lại trả `already_notified=true` (idempotent).
"""

import secrets
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException
from sqlalchemy import select

from app.api.approvals import _decide_approval
from app.api.payments import _extract_webhook_secret
from app.config import settings
from app.db import SessionLocal
from app.models import Ticket
from app.schemas import (
    ApprovalDecidedWebhookRequest,
    ApprovalDecidedWebhookResponse,
    ApprovalDecisionRequest,
)
from app.services.approval_core import AWAITING_APPROVAL_STATUSES, normalize_approval_code
from app.services.approval_notify import NOTIFIED_KEY, stage_decision_notices, sync_agent_memory

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


@router.post("/approval-decided", response_model=ApprovalDecidedWebhookResponse)
async def handle_approval_decided(
    req: ApprovalDecidedWebhookRequest,
    background_tasks: BackgroundTasks,
    authorization: Annotated[str | None, Header()] = None,
) -> ApprovalDecidedWebhookResponse:
    expected_key = settings.approval_webhook_api_key.get_secret_value().strip()
    if not expected_key:
        raise HTTPException(
            status_code=503,
            detail="Máy chủ chưa cấu hình APPROVAL_WEBHOOK_API_KEY cho webhook duyệt phiếu.",
        )
    provided_key = _extract_webhook_secret(authorization)
    if not provided_key or not secrets.compare_digest(provided_key, expected_key):
        raise HTTPException(status_code=401, detail="Webhook API key không hợp lệ.")

    code = normalize_approval_code(req.code)
    if code is None:
        raise HTTPException(status_code=400, detail="Mã yêu cầu duyệt phải có dạng AP-xxxx.")

    if req.decision is not None:
        try:
            decision_res = await _decide_approval(
                code=code,
                decision=req.decision,
                req=ApprovalDecisionRequest(
                    reviewer_note=req.reviewer_note,
                    approved_discount_pct=req.approved_discount_pct,
                    assign_order_code=req.assign_order_code,
                ),
                background_tasks=background_tasks,
            )
            return ApprovalDecidedWebhookResponse(
                ok=True,
                code=code,
                status=decision_res.approval.status,
                order_updated=decision_res.order_updated,
                already_notified=False,
                notified_sessions=decision_res.customer_notified_sessions,
            )
        except HTTPException as exc:
            # Nếu phiếu vừa được xử lý trước đó với CÙNG quyết định (retry webhook), rơi xuống
            # nhánh kiểm tra idempotent bên dưới thay vì báo lỗi 409.
            if exc.status_code != 409:
                raise

    async with SessionLocal() as session:
        async with session.begin():
            ticket = (
                await session.execute(
                    select(Ticket)
                    .where(Ticket.code == code, Ticket.kind == "approval")
                    .with_for_update()
                )
            ).scalars().first()
            if ticket is None:
                raise HTTPException(status_code=404, detail=f"Không tìm thấy yêu cầu {code}.")
            if ticket.status in AWAITING_APPROVAL_STATUSES or ticket.status not in {
                "approved",
                "rejected",
            }:
                raise HTTPException(
                    status_code=409,
                    detail=f"Yêu cầu {code} chưa được Chủ shop quyết định ({ticket.status}).",
                )
            if req.decision is not None and ticket.status != req.decision:
                raise HTTPException(
                    status_code=409,
                    detail=f"Yêu cầu {code} đã được xử lý trước đó ({ticket.status}).",
                )
            already = bool((ticket.payload or {}).get(NOTIFIED_KEY))
            notices = [] if already else await stage_decision_notices(session, ticket)
            status = str(ticket.status)

    background_tasks.add_task(sync_agent_memory, notices)
    return ApprovalDecidedWebhookResponse(
        ok=True,
        code=code,
        status=status,
        order_updated=False,
        already_notified=already,
        notified_sessions=len({n.session_id for n in notices}),
    )
