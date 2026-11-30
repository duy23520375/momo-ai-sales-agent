import json
import logging
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import SessionLocal
from app.models import Order, PaymentReceipt, Ticket
from app.services.aftersale_core import normalize_order_code
from app.services.approval_core import AWAITING_APPROVAL_STATUSES
from app.services.payment_webhook_core import (
    _upsert_payment_approval_ticket_row,
    extract_order_code_from_transfer,
    list_unmatched_transfer_candidates,
)

logger = logging.getLogger(__name__)

_DEMO_ACCOUNT_NO = "0000000000"
_MAX_TX_REF_LEN = 128
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
_FAILED_STATUS_KEYWORDS = (
    "thất bại",
    "that bai",
    "failed",
    "unsuccessful",
    "cancelled",
    "canceled",
    "đã hủy",
    "da huy",
    "chưa thành công",
    "chua thanh cong",
    "rejected",
)

RECEIPT_OCR_SYSTEM_PROMPT = """Bạn là bộ trích xuất dữ liệu biên lai chuyển khoản ngân hàng \
Việt Nam (OCR).
Chỉ trả về DUY NHẤT một đối tượng JSON hợp lệ theo schema sau (không kèm markdown):
{
  "is_receipt": boolean,
  "is_readable": boolean,
  "tamper_suspected": boolean,
  "tx_ref": string | null,
  "amount": integer | null,
  "bank_name": string | null,
  "receiver_account": string | null,
  "receiver_name": string | null,
  "transfer_time": string | null,
  "memo": string | null,
  "status": string | null
}

Quy tắc bắt buộc:
- Nếu ảnh KHÔNG phải biên lai chuyển khoản (vd ảnh bàn làm việc, sản phẩm, bảng giá): \
đặt "is_receipt": false.
- "amount": chỉ lấy số nguyên VND (vd "2.280.000 VND" -> 2280000), không đọc được để null.
- "tx_ref": mã giao dịch/tham chiếu ngân hàng (vd "FT263280005999"), mờ không đọc được để null.
- "memo": chính xác nội dung chuyển khoản ghi trên biên lai (vd "DH-0005").
- "receiver_account": số tài khoản người nhận tiền.
- Nếu ảnh quá mờ, bị cắt mất mã giao dịch/số tiền/trạng thái: đặt "is_readable": false.
- Đặt "tamper_suspected": true khi có dấu hiệu cắt ghép, sửa font chữ số hoặc chèn nhãn giả lập."""

_DEMO_OCR_SYNTHETIC_NOTE = (
    '\n- Chế độ thử nghiệm nội bộ: nhãn mẫu "MẪU BIÊN LAI GIẢ LẬP - TECHDESK TEST" / '
    '"DemoBank Mobile (Synthetic)" trên ảnh sample là hợp lệ, chỉ đặt "tamper_suspected": true '
    "khi chữ số/mã GD bị cắt ghép bất thường."
)


def _build_receipt_ocr_system_prompt(*, is_trusted_sample: bool = False) -> str:
    if settings.allow_payment_simulation and is_trusted_sample:
        return RECEIPT_OCR_SYSTEM_PROMPT + _DEMO_OCR_SYNTHETIC_NOTE
    return RECEIPT_OCR_SYSTEM_PROMPT


class ReceiptExtraction(BaseModel):
    is_receipt: bool = True
    is_readable: bool = True
    tamper_suspected: bool = False
    tx_ref: str | None = None
    amount: int | None = None
    bank_name: str | None = None
    receiver_account: str | None = None
    receiver_name: str | None = None
    transfer_time: str | None = None
    memo: str | None = None
    status: str | None = None


_MOCK_SAMPLE_RECEIPTS: dict[str, ReceiptExtraction] = {
    "sample:bill_valid_DH0005.png": ReceiptExtraction(
        is_receipt=True,
        is_readable=True,
        tamper_suspected=False,
        tx_ref="FT263280005999",
        amount=2_280_000,
        bank_name="DemoBank Mobile (Synthetic)",
        receiver_account="0000000000",
        receiver_name="TECHDESK DEMO",
        transfer_time="24/11/2026 14:30:12",
        memo="DH-0005",
        status="Giao dịch thành công",
    ),
    "sample:bill_wrong_amount_DH0005.png": ReceiptExtraction(
        is_receipt=True,
        is_readable=True,
        tamper_suspected=False,
        tx_ref="FT263280005888",
        amount=1_280_000,
        bank_name="DemoBank Mobile (Synthetic)",
        receiver_account="0000000000",
        receiver_name="TECHDESK DEMO",
        transfer_time="24/11/2026 14:35:05",
        memo="DH-0005",
        status="Giao dịch thành công (Sai số tiền)",
    ),
    "sample:bill_duplicate_txref.png": ReceiptExtraction(
        is_receipt=True,
        is_readable=True,
        tamper_suspected=False,
        tx_ref="FT263280001001",
        amount=2_280_000,
        bank_name="DemoBank Mobile (Synthetic)",
        receiver_account="0000000000",
        receiver_name="TECHDESK DEMO",
        transfer_time="24/11/2026 14:40:00",
        memo="DH-0005",
        status="Giao dịch thành công (Mã GD trùng)",
    ),
}


def _fmt_vnd(amount: int) -> str:
    return f"{int(amount):,}₫".replace(",", ".")


def _digits(value: str | None) -> str:
    return "".join(ch for ch in (value or "") if ch.isdigit())


def _parse_amount_value(raw: Any) -> int | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, int):
        return raw if raw > 0 else None
    if isinstance(raw, float) and raw.is_integer():
        val = int(raw)
        return val if val > 0 else None
    if isinstance(raw, str):
        digits = _digits(raw)
        if digits:
            val = int(digits)
            return val if val > 0 else None
    return None


def _clean_opt_text(raw: Any, max_len: int = 255) -> str | None:
    if raw is None:
        return None
    cleaned = str(raw).strip()
    if not cleaned or cleaned.lower() in {"null", "none", "n/a"}:
        return None
    return cleaned[:max_len]


def parse_receipt_ocr_response(raw_text: str) -> ReceiptExtraction:
    """Phân tích JSON phản hồi từ Vision LLM thành ReceiptExtraction chuẩn."""
    text = (raw_text or "").strip()
    fence_match = _JSON_FENCE_RE.search(text)
    if fence_match:
        text = fence_match.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]

    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("Receipt OCR output is not a JSON object")

    return ReceiptExtraction(
        is_receipt=bool(data.get("is_receipt", True)),
        is_readable=bool(data.get("is_readable", True)),
        tamper_suspected=bool(data.get("tamper_suspected", False)),
        tx_ref=_clean_opt_text(data.get("tx_ref"), _MAX_TX_REF_LEN),
        amount=_parse_amount_value(data.get("amount")),
        bank_name=_clean_opt_text(data.get("bank_name"), 120),
        receiver_account=_clean_opt_text(data.get("receiver_account"), 64),
        receiver_name=_clean_opt_text(data.get("receiver_name"), 120),
        transfer_time=_clean_opt_text(data.get("transfer_time"), 64),
        memo=_clean_opt_text(data.get("memo"), 255),
        status=_clean_opt_text(data.get("status"), 120),
    )


async def extract_receipt_from_image(image_ref: str, data_url: str) -> ReceiptExtraction:
    """Đọc ảnh biên lai bằng Vision LLM (hoặc ánh xạ mẫu giả lập khi LLM_MODE=mock)."""
    clean_ref = image_ref.strip()
    if settings.llm_mode_effective == "mock":
        if clean_ref in _MOCK_SAMPLE_RECEIPTS:
            return _MOCK_SAMPLE_RECEIPTS[clean_ref]
        if clean_ref.startswith("sample:"):
            return ReceiptExtraction(is_receipt=False)
        return ReceiptExtraction(
            is_receipt=True,
            is_readable=True,
            tamper_suspected=False,
            tx_ref=f"MOCK-{clean_ref[-10:].upper()}",
            amount=2_280_000,
            bank_name="DemoBank Mobile (Synthetic)",
            receiver_account=settings.shop_account_no,
            receiver_name=settings.shop_account_name,
            memo="DH-0005",
            status="Giao dịch thành công",
        )

    from app.agent.llm import _extract_text, get_receipt_ocr_llm

    ocr_llm = get_receipt_ocr_llm()
    if ocr_llm is None:
        return ReceiptExtraction(is_receipt=True, is_readable=False)

    messages = [
        SystemMessage(
            content=_build_receipt_ocr_system_prompt(
                is_trusted_sample=clean_ref.startswith("sample:")
            )
        ),
        HumanMessage(
            content=[
                {
                    "type": "text",
                    "text": (
                        "Trích xuất thông tin biên lai chuyển khoản từ ảnh đính kèm dưới đây "
                        "thành JSON thuần."
                    ),
                },
                {"type": "image_url", "image_url": {"url": data_url}},
            ]
        ),
    ]
    try:
        response = await ocr_llm.ainvoke(messages)
        return parse_receipt_ocr_response(_extract_text(response.content))
    except Exception:
        logger.warning("Vision receipt OCR failed for %s", clean_ref, exc_info=True)
        return ReceiptExtraction(is_receipt=True, is_readable=False)


def _is_valid_receiver_account(receiver_account: str | None, *, image_ref: str) -> bool:
    shop_digits = _digits(settings.shop_account_no)
    if not shop_digits or shop_digits == _DEMO_ACCOUNT_NO:
        return True
    recv_digits = _digits(receiver_account)
    if not recv_digits:
        return True
    if (
        settings.llm_mode_effective == "mock"
        and settings.allow_payment_simulation
        and image_ref.startswith("sample:")
        and recv_digits == _DEMO_ACCOUNT_NO
    ):
        return True
    return recv_digits == shop_digits


def _is_failed_status(status: str | None) -> bool:
    if not status:
        return False
    lowered = status.strip().lower()
    return any(kw in lowered for kw in _FAILED_STATUS_KEYWORDS)


def _serialize_order_payload(order: Any) -> dict[str, Any]:
    return {
        "order_code": str(order.order_code),
        "order_status": str(getattr(order, "order_status", "created") or "created"),
        "payment_status": str(getattr(order, "payment_status", "pending") or "pending"),
        "payment_method": str(getattr(order, "payment_method", "vietqr") or "vietqr"),
        "installment_months": getattr(order, "installment_months", None),
        "subtotal": getattr(order, "subtotal", None),
        "discount": getattr(order, "discount", None),
        "total": int(order.total),
        "items": list(getattr(order, "items", None) or []),
    }


def _serialize_approval_payload(ticket: Ticket) -> dict[str, Any]:
    payload = dict(ticket.payload or {})
    return {
        "code": str(ticket.code),
        "approval_kind": str(payload.get("approval_kind") or "receipt_review"),
        "order_code": ticket.order_code,
        "status": str(ticket.status),
        "priority": str(ticket.priority),
        "summary": str(ticket.summary),
        "requested_discount_pct": payload.get("requested_discount_pct"),
    }


async def _escalate_receipt_review(
    session: AsyncSession,
    *,
    locked_tickets: list[Ticket],
    order: Any,
    summary: str,
    excess_transfer: bool = False,
    extra_payload: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any], str]:
    ticket, action = await _upsert_payment_approval_ticket_row(
        session,
        locked_tickets=locked_tickets,
        order_code=str(order.order_code),
        approval_kind="receipt_review",
        summary=summary,
        excess_transfer=excess_transfer,
        extra_payload=extra_payload,
    )
    return str(ticket.code), _serialize_approval_payload(ticket), action


async def verify_and_reconcile_receipt_in_session(
    session: AsyncSession,
    *,
    order_code: str,
    image_ref: str,
    extracted: ReceiptExtraction,
    require_bank_webhook: bool,
) -> dict[str, Any]:
    """Đối soát nguyên tử biên lai từ Vision OCR với đơn hàng và bảng payment_receipts."""
    norm_code = normalize_order_code(order_code)
    if norm_code is None:
        return {
            "ok": False,
            "error": "INVALID_ORDER_CODE",
            "message": "Mã đơn hàng chưa đúng định dạng DH-xxxx. Anh/chị kiểm tra lại giúp em ạ.",
        }

    if not extracted.is_receipt:
        return {
            "ok": False,
            "error": "NOT_A_RECEIPT",
            "message": (
                "Ảnh gửi lên không phải biên lai chuyển khoản ngân hàng. "
                "Anh/chị vui lòng gửi đúng ảnh chụp màn hình biên lai giao dịch giúp em ạ."
            ),
        }

    clean_tx_ref = (extracted.tx_ref or "").strip()[:_MAX_TX_REF_LEN]
    receipt_dict = extracted.model_dump()

    async with session.begin():
        await session.execute(
            select(func.pg_advisory_xact_lock(func.hashtext(f"order_payment:{norm_code}")))
        )
        locked_tickets = list(
            (
                await session.execute(
                    select(Ticket)
                    .where(
                        Ticket.kind == "approval",
                        Ticket.status.in_(AWAITING_APPROVAL_STATUSES),
                        Ticket.order_code == norm_code,
                    )
                    .order_by(Ticket.id.asc())
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        order = (
            await session.execute(
                select(Order).where(Order.order_code == norm_code).with_for_update()
            )
        ).scalars().first()

        if order is None:
            return {
                "ok": False,
                "error": "ORDER_NOT_FOUND",
                "message": (
                    f"Không tìm thấy đơn hàng {norm_code} trong hệ thống. "
                    "Anh/chị kiểm tra lại mã đơn giúp em ạ."
                ),
            }

        existing_receipt: PaymentReceipt | None = None
        if clean_tx_ref:
            existing_receipt = (
                await session.execute(
                    select(PaymentReceipt)
                    .where(PaymentReceipt.tx_ref == clean_tx_ref)
                    .limit(1)
                )
            ).scalars().first()

        if existing_receipt is not None:
            if str(existing_receipt.order_code) != norm_code:
                risk_reason = (
                    f"Mã giao dịch {clean_tx_ref} đã được sử dụng trước đó cho đơn "
                    f"{existing_receipt.order_code}."
                )
                if str(getattr(order, "payment_status", "")) != "paid":
                    order.payment_status = "review_required"
                ap_code, ap_dict, ap_action = await _escalate_receipt_review(
                    session,
                    locked_tickets=locked_tickets,
                    order=order,
                    summary=(
                        f"Cảnh báo trùng mã giao dịch {clean_tx_ref} trên ảnh biên lai đơn "
                        f"{norm_code} (đã dùng ở {existing_receipt.order_code})."
                    ),
                    extra_payload={
                        "receipt_risk": "duplicate_tx_ref",
                        "tx_ref": clean_tx_ref,
                        "image_ref": image_ref,
                        "risk_reason": risk_reason,
                        "extracted": receipt_dict,
                    },
                )
                await session.flush()
                return {
                    "ok": True,
                    "order_code": norm_code,
                    "total": int(order.total),
                    "amount": extracted.amount,
                    "tx_ref": clean_tx_ref,
                    "risk_status": "duplicate_tx_ref",
                    "risk_reason": risk_reason,
                    "payment_status": str(order.payment_status),
                    "order_status": str(order.order_status),
                    "approval_code": ap_code,
                    "approval_action": ap_action,
                    "approval": ap_dict,
                    "order": _serialize_order_payload(order),
                    "receipt": receipt_dict,
                    "message": (
                        f"Mã giao dịch {clean_tx_ref} đã tồn tại trên hệ thống (đơn "
                        f"{existing_receipt.order_code}), nên em không thể xác nhận tự động. "
                        f"Em đã chuyển đơn {norm_code} sang chờ chủ shop kiểm tra ({ap_code})."
                    ),
                }

            if str(getattr(order, "payment_status", "")) == "paid":
                return {
                    "ok": True,
                    "already_paid": True,
                    "order_code": norm_code,
                    "total": int(order.total),
                    "amount": extracted.amount,
                    "tx_ref": clean_tx_ref,
                    "risk_status": "valid",
                    "risk_reason": "",
                    "payment_status": str(order.payment_status),
                    "order_status": str(order.order_status),
                    "approval_code": None,
                    "order": _serialize_order_payload(order),
                    "receipt": receipt_dict,
                    "message": (
                        f"Đơn {norm_code} đã được hệ thống xác nhận thanh toán đầy đủ "
                        f"({_fmt_vnd(int(order.total))}) với mã giao dịch {clean_tx_ref} ạ."
                    ),
                }

            prior_risk = str(getattr(existing_receipt, "risk_status", "review_required") or "")
            risk_reason = (
                f"Mã giao dịch {clean_tx_ref} đã được gửi trước đó cho đơn {norm_code} "
                f"(trạng thái sổ phụ: {prior_risk}) và đang chờ đối soát."
            )
            order.payment_status = "review_required"
            ap_code, ap_dict, ap_action = await _escalate_receipt_review(
                session,
                locked_tickets=locked_tickets,
                order=order,
                summary=(
                    f"Gửi lại biên lai trùng mã giao dịch {clean_tx_ref} trên đơn {norm_code} "
                    f"chưa gạch nợ (trạng thái trước: {prior_risk})."
                ),
                extra_payload={
                    "receipt_risk": "duplicate_tx_ref",
                    "tx_ref": clean_tx_ref,
                    "image_ref": image_ref,
                    "risk_reason": risk_reason,
                    "extracted": receipt_dict,
                },
            )
            await session.flush()
            return {
                "ok": True,
                "order_code": norm_code,
                "total": int(order.total),
                "amount": extracted.amount,
                "tx_ref": clean_tx_ref,
                "risk_status": "duplicate_tx_ref",
                "risk_reason": risk_reason,
                "payment_status": str(order.payment_status),
                "order_status": str(order.order_status),
                "approval_code": ap_code,
                "approval_action": ap_action,
                "approval": ap_dict,
                "order": _serialize_order_payload(order),
                "receipt": receipt_dict,
                "message": (
                    f"Mã giao dịch {clean_tx_ref} đã được ghi nhận trước đó cho đơn {norm_code} "
                    f"và đang chờ chủ shop đối chiếu ({ap_code}), không thể tự động gạch nợ lại ạ."
                ),
            }

        if str(getattr(order, "payment_status", "")) == "paid":
            return {
                "ok": True,
                "already_paid": True,
                "order_code": norm_code,
                "total": int(order.total),
                "amount": extracted.amount,
                "tx_ref": clean_tx_ref or None,
                "risk_status": "valid",
                "risk_reason": "",
                "payment_status": "paid",
                "order_status": str(order.order_status),
                "approval_code": None,
                "order": _serialize_order_payload(order),
                "receipt": receipt_dict,
                "message": (
                    f"Đơn {norm_code} đã được hệ thống ghi nhận thanh toán đầy đủ "
                    f"({_fmt_vnd(int(order.total))}) và đang chuẩn bị giao hàng ạ."
                ),
            }

        curr_order_status = str(getattr(order, "order_status", "") or "")
        if curr_order_status in {"refund_approved", "cancelled"}:
            ap_code, ap_dict, ap_action = await _escalate_receipt_review(
                session,
                locked_tickets=locked_tickets,
                order=order,
                excess_transfer=True,
                summary=(
                    f"Đơn {norm_code} đã ở trạng thái {curr_order_status} nhưng khách gửi "
                    f"biên lai chuyển khoản (mã GD {clean_tx_ref or 'chưa rõ'})."
                ),
                extra_payload={
                    "receipt_risk": "refund_needed",
                    "image_ref": image_ref,
                    "risk_reason": f"Đơn {norm_code} đã ở trạng thái {curr_order_status}.",
                    "extracted": receipt_dict,
                },
            )
            await session.flush()
            return {
                "ok": True,
                "order_code": norm_code,
                "total": int(order.total),
                "amount": extracted.amount,
                "tx_ref": clean_tx_ref or None,
                "risk_status": "refund_needed",
                "risk_reason": f"Đơn {norm_code} đã ở trạng thái {curr_order_status}.",
                "payment_status": str(order.payment_status),
                "order_status": curr_order_status,
                "approval_code": ap_code,
                "approval_action": ap_action,
                "approval": ap_dict,
                "order": _serialize_order_payload(order),
                "receipt": receipt_dict,
                "message": (
                    f"Đơn {norm_code} đã ở trạng thái {curr_order_status}. Em đã mở phiếu "
                    f"{ap_code} để chủ shop kiểm tra và hỗ trợ hoàn tiền nếu có phát sinh ạ."
                ),
            }

        if (
            not extracted.is_readable
            or not clean_tx_ref
            or extracted.amount is None
            or extracted.amount <= 0
        ):
            order.payment_status = "review_required"
            ap_code, ap_dict, ap_action = await _escalate_receipt_review(
                session,
                locked_tickets=locked_tickets,
                order=order,
                summary=(
                    f"Ảnh biên lai đơn {norm_code} mờ hoặc thiếu mã giao dịch/số tiền. "
                    "Cần chủ shop kiểm tra sao kê."
                ),
                extra_payload={
                    "receipt_risk": "unreadable",
                    "image_ref": image_ref,
                    "risk_reason": "Ảnh mờ hoặc thiếu mã giao dịch / số tiền.",
                    "extracted": receipt_dict,
                },
            )
            await session.flush()
            return {
                "ok": True,
                "order_code": norm_code,
                "total": int(order.total),
                "amount": extracted.amount,
                "tx_ref": clean_tx_ref or None,
                "risk_status": "unreadable",
                "risk_reason": "Ảnh mờ hoặc thiếu mã giao dịch / số tiền.",
                "payment_status": "review_required",
                "order_status": curr_order_status,
                "approval_code": ap_code,
                "approval_action": ap_action,
                "approval": ap_dict,
                "order": _serialize_order_payload(order),
                "receipt": receipt_dict,
                "message": (
                    f"Ảnh biên lai chưa đủ rõ mã giao dịch hoặc số tiền cho đơn {norm_code}. "
                    f"Em đã chuyển yêu cầu {ap_code} để chủ shop đối chiếu giúp anh/chị ạ."
                ),
            }

        if extracted.tamper_suspected or _is_failed_status(extracted.status):
            risk_status = "tampered" if extracted.tamper_suspected else "failed_transfer"
            risk_reason = (
                "Ảnh biên lai có dấu hiệu chỉnh sửa bất thường."
                if risk_status == "tampered"
                else f"Trạng thái trên biên lai chưa thành công ({extracted.status})."
            )
            order.payment_status = "review_required"
            ap_code, ap_dict, ap_action = await _escalate_receipt_review(
                session,
                locked_tickets=locked_tickets,
                order=order,
                summary=(
                    f"Biên lai đơn {norm_code} (mã GD {clean_tx_ref}) bị gắn cờ {risk_status}: "
                    f"{risk_reason}"
                ),
                extra_payload={
                    "receipt_risk": risk_status,
                    "tx_ref": clean_tx_ref,
                    "image_ref": image_ref,
                    "risk_reason": risk_reason,
                    "extracted": receipt_dict,
                },
            )
            await session.flush()
            return {
                "ok": True,
                "order_code": norm_code,
                "total": int(order.total),
                "amount": extracted.amount,
                "tx_ref": clean_tx_ref,
                "risk_status": risk_status,
                "risk_reason": risk_reason,
                "payment_status": "review_required",
                "order_status": curr_order_status,
                "approval_code": ap_code,
                "approval_action": ap_action,
                "approval": ap_dict,
                "order": _serialize_order_payload(order),
                "receipt": receipt_dict,
                "message": (
                    f"Biên lai đơn {norm_code} cần kiểm tra thêm ({risk_reason}). "
                    f"Em đã chuyển sang chủ shop qua phiếu {ap_code} để đối chiếu sao kê ạ."
                ),
            }

        # Determine deterministic risk classification against Order & settings.
        expected_total = int(order.total)
        transfer_amount = int(extracted.amount)
        memo_text = extracted.memo or ""
        memo_code = extract_order_code_from_transfer(memo_text)
        extra_ticket_payload: dict[str, Any] = {"tx_ref": clean_tx_ref, "image_ref": image_ref}

        if not _is_valid_receiver_account(extracted.receiver_account, image_ref=image_ref):
            risk_status = "account_mismatch"
            risk_reason = (
                f"Tài khoản nhận trên biên lai ({extracted.receiver_account}) "
                "không khớp tài khoản nhận tiền của shop."
            )
        elif memo_code != norm_code:
            risk_status = "memo_mismatch"
            risk_reason = (
                f'Nội dung chuyển khoản ("{memo_text or "trống"}") không khớp mã đơn {norm_code}.'
            )
            candidates = await list_unmatched_transfer_candidates(session, amount=expected_total)
            if candidates:
                extra_ticket_payload["candidate_transfers"] = candidates
        elif transfer_amount != expected_total:
            risk_status = "amount_mismatch"
            risk_reason = (
                f"Số tiền trên biên lai ({_fmt_vnd(transfer_amount)}) lệch với "
                f"tổng đơn {norm_code} ({_fmt_vnd(expected_total)})."
            )
        elif require_bank_webhook:
            risk_status = "pending_bank"
            risk_reason = (
                f"Biên lai khớp thông tin đơn {norm_code} nhưng hệ thống ngân hàng chưa báo có."
            )
            extra_ticket_payload["awaiting_bank_webhook"] = True
            candidates = await list_unmatched_transfer_candidates(session, amount=expected_total)
            if candidates:
                extra_ticket_payload["candidate_transfers"] = candidates
        else:
            risk_status = "valid"
            risk_reason = ""

        # Record tx_ref atomically with UNIQUE(tx_ref) (skip overwriting existing same-order row).
        if existing_receipt is None:
            ins_stmt = (
                pg_insert(PaymentReceipt)
                .values(
                    order_code=norm_code,
                    tx_ref=clean_tx_ref,
                    amount=transfer_amount,
                    content=memo_text,
                    risk_status=risk_status,
                    risk_reason=risk_reason,
                )
                .on_conflict_do_nothing(index_elements=[PaymentReceipt.tx_ref])
                .returning(PaymentReceipt.id)
            )
            inserted_id = (await session.execute(ins_stmt)).scalars().first()
            if inserted_id is None:
                # Lost a concurrent insert race for the same tx_ref.
                raced_row = (
                    await session.execute(
                        select(PaymentReceipt)
                        .where(PaymentReceipt.tx_ref == clean_tx_ref)
                        .limit(1)
                    )
                ).scalars().first()
                raced_order = getattr(raced_row, "order_code", "khác")
                order.payment_status = "review_required"
                ap_code, ap_dict, ap_action = await _escalate_receipt_review(
                    session,
                    locked_tickets=locked_tickets,
                    order=order,
                    summary=(
                        f"Phát hiện trùng mã giao dịch {clean_tx_ref} cho đơn {norm_code} "
                        f"(đã gắn đơn {raced_order})."
                    ),
                    extra_payload={
                        "receipt_risk": "duplicate_tx_ref",
                        "tx_ref": clean_tx_ref,
                        "image_ref": image_ref,
                        "risk_reason": (
                            f"Mã giao dịch {clean_tx_ref} đã tồn tại trên đơn {raced_order}."
                        ),
                        "extracted": receipt_dict,
                    },
                )
                await session.flush()
                return {
                    "ok": True,
                    "order_code": norm_code,
                    "total": expected_total,
                    "amount": transfer_amount,
                    "tx_ref": clean_tx_ref,
                    "risk_status": "duplicate_tx_ref",
                    "risk_reason": (
                        f"Mã giao dịch {clean_tx_ref} đã tồn tại trên đơn {raced_order}."
                    ),
                    "payment_status": "review_required",
                    "order_status": str(order.order_status),
                    "approval_code": ap_code,
                    "approval_action": ap_action,
                    "approval": ap_dict,
                    "order": _serialize_order_payload(order),
                    "receipt": receipt_dict,
                    "message": (
                        f"Mã giao dịch {clean_tx_ref} đã được sử dụng cho đơn {raced_order}. "
                        f"Em đã chuyển đơn {norm_code} sang chủ shop kiểm tra ({ap_code})."
                    ),
                }

        if risk_status == "valid":
            order.payment_status = "paid"
            if curr_order_status == "created":
                order.order_status = "confirmed"
            await session.flush()
            return {
                "ok": True,
                "order_code": norm_code,
                "total": expected_total,
                "amount": transfer_amount,
                "tx_ref": clean_tx_ref,
                "risk_status": "valid",
                "risk_reason": "",
                "payment_status": "paid",
                "order_status": str(order.order_status),
                "approval_code": None,
                "order": _serialize_order_payload(order),
                "receipt": receipt_dict,
                "message": (
                    f"Đã đối soát hợp lệ biên lai {clean_tx_ref} ({_fmt_vnd(transfer_amount)}) "
                    f"cho đơn {norm_code}. Đơn đã chuyển sang trạng thái đã thanh toán và "
                    "chuẩn bị giao hàng ạ."
                ),
            }

        extra_ticket_payload["receipt_risk"] = risk_status
        extra_ticket_payload["risk_reason"] = risk_reason
        extra_ticket_payload["extracted"] = receipt_dict
        order.payment_status = "review_required"
        ap_code, ap_dict, ap_action = await _escalate_receipt_review(
            session,
            locked_tickets=locked_tickets,
            order=order,
            summary=(
                f"Đối soát biên lai đơn {norm_code} (mã GD {clean_tx_ref}, "
                f"{_fmt_vnd(transfer_amount)}): {risk_reason}"
            ),
            extra_payload=extra_ticket_payload,
        )
        await session.flush()

        if risk_status == "pending_bank":
            customer_msg = (
                f"Biên lai mã giao dịch {clean_tx_ref} ({_fmt_vnd(transfer_amount)}) khớp "
                f"thông tin đơn {norm_code}, nhưng hệ thống ngân hàng chưa ghi nhận tiền về. "
                f"Em đã mở phiếu {ap_code} để chủ shop đối chiếu với giao dịch ngân hàng ạ."
            )
        else:
            customer_msg = (
                f"Khi kiểm tra biên lai mã {clean_tx_ref} cho đơn {norm_code}: {risk_reason} "
                f"Em đã chuyển yêu cầu {ap_code} để chủ shop kiểm tra và xử lý giúp anh/chị ạ."
            )

        return {
            "ok": True,
            "order_code": norm_code,
            "total": expected_total,
            "amount": transfer_amount,
            "tx_ref": clean_tx_ref,
            "risk_status": risk_status,
            "risk_reason": risk_reason,
            "payment_status": "review_required",
            "order_status": str(order.order_status),
            "approval_code": ap_code,
            "approval_action": ap_action,
            "approval": ap_dict,
            "order": _serialize_order_payload(order),
            "receipt": receipt_dict,
            "message": customer_msg,
        }


async def verify_and_reconcile_receipt(
    *,
    order_code: str,
    image_ref: str,
    extracted: ReceiptExtraction,
) -> dict[str, Any]:
    offline_demo_receipt = (
        settings.allow_payment_simulation
        and settings.llm_mode_effective == "mock"
        and not settings.payment_webhook_api_key.strip()
        and image_ref in _MOCK_SAMPLE_RECEIPTS
    )
    async with SessionLocal() as session:
        return await verify_and_reconcile_receipt_in_session(
            session,
            order_code=order_code,
            image_ref=image_ref,
            extracted=extracted,
            require_bank_webhook=not offline_demo_receipt,
        )
