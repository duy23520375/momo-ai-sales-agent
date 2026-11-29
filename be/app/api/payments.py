import secrets
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_session
from app.models import ChatMessage, Order
from app.schemas import (
    OrderPaymentStatusResponse,
    PaymentWebhookResponse,
    SepayWebhookRequest,
    SimulatePaymentRequest,
)
from app.services.aftersale_core import normalize_order_code
from app.services.payment_webhook_core import reconcile_incoming_transfer

router = APIRouter(prefix="/api", tags=["payments"])


def _extract_webhook_secret(authorization: str | None) -> str:
    if not authorization:
        return ""
    raw = authorization.strip()
    for prefix in ("Apikey ", "apikey ", "APIKEY ", "Bearer ", "bearer "):
        if raw.startswith(prefix):
            return raw[len(prefix) :].strip()
    return ""


_DEMO_ACCOUNT_NO = "0000000000"


def _digits(value: str | None) -> str:
    return "".join(ch for ch in (value or "") if ch.isdigit())


def _is_shop_account(account_number: str | None, sub_account: str | None) -> bool:
    """A SePay account can link several bank accounts: only transfers into the shop's
    configured account may settle orders. Skipped while the demo placeholder is configured
    or when SePay omits the account fields (nothing to compare against)."""
    shop_no = _digits(settings.shop_account_no)
    if not shop_no or shop_no == _DEMO_ACCOUNT_NO:
        return True
    candidates = {_digits(account_number), _digits(sub_account)} - {""}
    return not candidates or shop_no in candidates


@router.post("/webhooks/sepay", response_model=PaymentWebhookResponse)
async def handle_sepay_webhook(
    payload: SepayWebhookRequest,
    authorization: Annotated[str | None, Header()] = None,
) -> PaymentWebhookResponse:
    expected_key = settings.payment_webhook_api_key.strip()
    if not expected_key:
        raise HTTPException(
            status_code=503,
            detail="Máy chủ chưa cấu hình PAYMENT_WEBHOOK_API_KEY cho cổng Webhook.",
        )

    provided_key = _extract_webhook_secret(authorization)
    if not provided_key or not secrets.compare_digest(provided_key, expected_key):
        raise HTTPException(status_code=401, detail="Webhook API key không hợp lệ.")

    if (payload.transferType or "").strip().lower() != "in":
        return PaymentWebhookResponse(
            ok=True,
            ignored=True,
            duplicate=False,
            tx_ref=str(payload.id or payload.referenceCode or ""),
            order_code=None,
            order_updated=False,
            risk_status="ignored",
            message="Bỏ qua biến động tiền ra (transferType != 'in').",
        )

    if payload.transferAmount <= 0:
        return PaymentWebhookResponse(
            ok=True,
            ignored=True,
            duplicate=False,
            tx_ref=str(payload.id or payload.referenceCode or ""),
            order_code=None,
            order_updated=False,
            risk_status="ignored",
            message="Bỏ qua giao dịch có số tiền không dương.",
        )

    if not _is_shop_account(payload.accountNumber, payload.subAccount):
        return PaymentWebhookResponse(
            ok=True,
            ignored=True,
            duplicate=False,
            tx_ref=str(payload.id or payload.referenceCode or ""),
            order_code=None,
            order_updated=False,
            risk_status="ignored",
            message="Bỏ qua giao dịch vào tài khoản ngân hàng khác tài khoản nhận tiền của shop.",
        )

    if payload.id is not None and str(payload.id).strip():
        tx_ref = f"SEPAY-{str(payload.id).strip()}"
    elif payload.referenceCode and payload.referenceCode.strip():
        tx_ref = f"SEPAY-REF-{payload.referenceCode.strip()}"
    else:
        raise HTTPException(status_code=422, detail="Thiếu định danh giao dịch (id/referenceCode).")

    content_parts = [
        part.strip()
        for part in (payload.content, payload.description)
        if isinstance(part, str) and part.strip()
    ]
    if payload.id is not None and str(payload.id).strip() and payload.referenceCode:
        ref_code = payload.referenceCode.strip()
        if ref_code and ref_code not in " ".join(content_parts):
            content_parts.append(f"[REF:{ref_code}]")
    combined_content = " ".join(content_parts)
    result = await reconcile_incoming_transfer(
        tx_ref=tx_ref,
        transfer_amount=payload.transferAmount,
        content=combined_content,
        code_hint=payload.code,
    )
    return PaymentWebhookResponse(**result)


async def _session_owns_order_artifact(
    session: AsyncSession,
    session_id: str,
    order_code: str,
) -> bool:
    clean_sid = (session_id or "").strip()
    if not clean_sid or len(clean_sid) > 128:
        return False
    traces = (
        await session.execute(
            select(ChatMessage.trace).where(
                ChatMessage.session_id == clean_sid,
                ChatMessage.role == "assistant",
            )
        )
    ).scalars().all()
    for trace in traces:
        if not isinstance(trace, dict):
            continue
        for art in trace.get("artifacts") or []:
            if (
                isinstance(art, dict)
                and art.get("type") in {"order", "qr", "vietqr"}
                and art.get("order_code") == order_code
            ):
                return True
    return False


@router.get("/orders/{order_code}/payment-status", response_model=OrderPaymentStatusResponse)
async def get_order_payment_status(
    order_code: str,
    session_id: Annotated[str, Query(min_length=1, max_length=128)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> OrderPaymentStatusResponse:
    norm_code = normalize_order_code(order_code)
    if norm_code is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn hàng.")

    if not await _session_owns_order_artifact(session, session_id, norm_code):
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn hàng trong phiên này.")

    row = (
        await session.execute(
            select(
                Order.order_code,
                Order.order_status,
                Order.payment_status,
                Order.payment_method,
                Order.total,
                Order.discount,
            )
            .where(Order.order_code == norm_code)
            .limit(1)
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn hàng.")

    return OrderPaymentStatusResponse(
        order_code=str(row.order_code),
        order_status=str(row.order_status),
        payment_status=str(row.payment_status),
        payment_method=str(row.payment_method),
        total=int(row.total),
        discount=int(row.discount),
        allow_simulation=bool(settings.allow_payment_simulation),
    )


@router.post("/orders/{order_code}/simulate-payment", response_model=PaymentWebhookResponse)
async def simulate_order_payment(
    order_code: str,
    req: SimulatePaymentRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PaymentWebhookResponse:
    if not settings.allow_payment_simulation:
        raise HTTPException(
            status_code=403,
            detail="Chế độ giả lập thanh toán đang tắt trên môi trường này.",
        )

    norm_code = normalize_order_code(order_code)
    if norm_code is None:
        raise HTTPException(status_code=404, detail="Mã đơn hàng không hợp lệ.")

    if not await _session_owns_order_artifact(session, req.session_id, norm_code):
        raise HTTPException(status_code=404, detail="Không tìm thấy đơn hàng trong phiên này.")

    order_total = (
        await session.execute(
            select(Order.total).where(Order.order_code == norm_code).limit(1)
        )
    ).scalars().first()
    if order_total is None:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy đơn hàng {norm_code}.")

    # Release the read-only dependency transaction before opening the write session.
    await session.rollback()

    amount = int(req.amount) if req.amount is not None else int(order_total)
    # Always force SIM- prefix so simulated transfers can never collide with or poison SEPAY-<id>.
    tx_ref = f"SIM-{norm_code}-{uuid4().hex[:10].upper()}"
    transfer_content = (
        req.content.strip()
        if req.content and req.content.strip()
        else f"CHUYEN KHOAN {norm_code}"
    )

    result: dict[str, Any] = await reconcile_incoming_transfer(
        tx_ref=tx_ref,
        transfer_amount=amount,
        content=transfer_content,
        code_hint=norm_code,
    )
    return PaymentWebhookResponse(**result)
