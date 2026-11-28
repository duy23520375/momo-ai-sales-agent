import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Ticket
from app.services.aftersale_core import normalize_order_code

APPROVAL_CODE_RE = re.compile(r"^AP-\d{4,}$")
AWAITING_APPROVAL_STATUSES = ("pending", "open")
VALID_APPROVAL_STATUSES = {"pending", "open", "approved", "rejected"}
MIN_B2B_APPROVAL_DISCOUNT_PCT = 11
MAX_B2B_APPROVAL_DISCOUNT_PCT = 50
ORDER_REQUIRED_APPROVAL_KINDS = {"receipt_review", "refund_exception"}


def discount_items_key(items: Any) -> dict[str, int]:
    if not isinstance(items, list):
        return {}
    quantities: dict[str, int] = {}
    for item in items:
        if not isinstance(item, dict):
            return {}
        sku, qty = item.get("sku"), item.get("qty")
        if not isinstance(sku, str) or not sku.strip() or type(qty) is not int or qty < 1:
            return {}
        normalized = sku.strip().upper()
        quantities[normalized] = quantities.get(normalized, 0) + qty
    return quantities


def _draft_discounts(chat_session_id: str):
    return select(Ticket).where(
        Ticket.kind == "approval",
        Ticket.payload["approval_kind"].astext == "b2b_discount",
        Ticket.payload["draft_session_id"].astext == chat_session_id,
    )


def _approved_draft_pct(ticket: Ticket) -> int | None:
    pct = (ticket.payload or {}).get("approved_discount_pct")
    if ticket.status == "approved" and type(pct) is int and 1 <= pct <= 50:
        return pct
    return None


async def find_draft_discount(
    session: AsyncSession, chat_session_id: str, items: list[dict[str, Any]], *, lock: bool = False,
) -> Ticket | None:
    """Only the latest approval for the same session and exact basket can apply."""
    basket = discount_items_key(items)
    if not chat_session_id or not basket:
        return None
    stmt = (
        _draft_discounts(chat_session_id)
        .where(Ticket.payload["draft_items"] == basket)
        .order_by(Ticket.id.desc())
        .limit(1)
    )
    ticket = (await session.execute(stmt.with_for_update() if lock else stmt)).scalars().first()
    if ticket is None or ticket.order_code is not None or ticket.status == "rejected":
        return None
    if _approved_draft_pct(ticket) is not None:
        return ticket
    if lock and ticket.status in AWAITING_APPROVAL_STATUSES:
        return ticket
    return None


async def load_approved_discount_context(
    session: AsyncSession, chat_session_id: str,
) -> list[tuple[str, int]]:
    tickets = (await session.execute(
        _draft_discounts(chat_session_id).order_by(Ticket.id.desc()).limit(20)
    )).scalars().all()
    decisions: list[tuple[str, int]] = []
    seen: set[tuple[tuple[str, int], ...]] = set()
    for ticket in tickets:
        basket = (ticket.payload or {}).get("draft_items")
        if not isinstance(basket, dict) or not basket:
            continue
        key = tuple(sorted(basket.items()))
        if key in seen:
            continue
        seen.add(key)
        if ticket.order_code is not None:
            continue
        pct = _approved_draft_pct(ticket)
        if pct is not None:
            decisions.append((ticket.code, pct))
    return decisions

APPROVAL_KIND_ALIASES = {
    "b2b_discount": "b2b_discount",
    "bulk_discount": "b2b_discount",
    "wholesale_discount": "b2b_discount",
    "wholesale": "b2b_discount",
    "discount": "b2b_discount",
    "giam gia si": "b2b_discount",
    "giảm giá sỉ": "b2b_discount",
    "giam si": "b2b_discount",
    "giảm sỉ": "b2b_discount",
    "chiet khau": "b2b_discount",
    "chiết khấu": "b2b_discount",
    "receipt_review": "receipt_review",
    "receipt": "receipt_review",
    "bill": "receipt_review",
    "bill nghi van": "receipt_review",
    "bill nghi vấn": "receipt_review",
    "nghi van": "receipt_review",
    "nghi vấn": "receipt_review",
    "refund_exception": "refund_exception",
    "refund": "refund_exception",
    "exchange": "refund_exception",
    "doi tra": "refund_exception",
    "đổi trả": "refund_exception",
    "hoan tien": "refund_exception",
    "hoàn tiền": "refund_exception",
}


@dataclass(frozen=True)
class ApprovalRequestInput:
    approval_kind: str
    summary: str
    order_code: str | None
    requested_discount_pct: int | None
    priority: str


def normalize_approval_kind(raw: str | None) -> str:
    """Chuẩn hóa loại yêu cầu duyệt về b2b_discount | receipt_review | refund_exception."""
    if raw is None or not raw.strip():
        raise ValueError("Empty approval kind")
    cleaned = " ".join(raw.strip().lower().split())
    if cleaned not in APPROVAL_KIND_ALIASES:
        raise ValueError(f"Unsupported approval kind: {raw}")
    return APPROVAL_KIND_ALIASES[cleaned]


def normalize_approval_code(raw: str | None) -> str | None:
    """Chuẩn hóa mã yêu cầu duyệt dạng AP-xxxx."""
    if not raw or not raw.strip():
        return None
    cleaned = raw.strip().upper()
    return cleaned if APPROVAL_CODE_RE.match(cleaned) else None


def format_approval_code(ticket_id: int) -> str:
    """Định dạng mã yêu cầu duyệt AP-xxxx từ id tự tăng."""
    return f"AP-{int(ticket_id):04d}"


def compute_order_updates_for_decision(
    approval_kind: str,
    decision: Literal["approved", "rejected"],
) -> dict[str, str]:
    """Xác định các trường cần cập nhật trên bảng orders khi chủ shop duyệt/từ chối."""
    if approval_kind == "receipt_review":
        if decision == "approved":
            return {"payment_status": "paid", "order_status": "confirmed"}
        return {"payment_status": "pending"}
    if approval_kind == "refund_exception" and decision == "approved":
        return {"order_status": "refund_approved"}
    return {}


def compute_discounted_order_totals(subtotal: int, discount_pct: int) -> tuple[int, int]:
    """Tính tiền chiết khấu và tổng đơn hàng bằng Decimal + ROUND_HALF_UP chuẩn pricing_core."""
    subtotal_dec = Decimal(int(subtotal))
    discount_dec = (subtotal_dec * Decimal(int(discount_pct)) / Decimal("100")).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    total_dec = max(Decimal("0"), subtotal_dec - discount_dec)
    return int(discount_dec), int(total_dec)


def prepare_approval_request(
    kind: str | None,
    summary: str | None,
    order_code: str | None = None,
    requested_discount_pct: Any = None,
) -> tuple[ApprovalRequestInput | None, dict[str, Any] | None]:
    """Validate và chuẩn hóa dữ liệu đầu vào trước khi tạo phiếu chờ duyệt AP-xxxx."""
    try:
        norm_kind = normalize_approval_kind(kind)
    except ValueError:
        return None, {
            "ok": False,
            "error": "INVALID_APPROVAL_KIND",
            "message": (
                "Loại yêu cầu duyệt chỉ hỗ trợ: b2b_discount, receipt_review hoặc refund_exception."
            ),
        }

    if summary is None or not str(summary).strip():
        return None, {
            "ok": False,
            "error": "MISSING_SUMMARY",
            "message": "Vui lòng mô tả rõ lý do cần chủ shop phê duyệt ạ.",
        }

    norm_order_code: str | None = None
    if order_code is not None and str(order_code).strip():
        cleaned_order = str(order_code).strip()
        if cleaned_order.lower() not in {"null", "none", "n/a"}:
            norm_order_code = normalize_order_code(cleaned_order)
            if norm_order_code is None:
                return None, {
                    "ok": False,
                    "error": "INVALID_ORDER_CODE",
                    "message": "Mã đơn hàng chưa đúng định dạng DH-xxxx.",
                }

    if norm_kind in ORDER_REQUIRED_APPROVAL_KINDS and norm_order_code is None:
        return None, {
            "ok": False,
            "error": "MISSING_ORDER_CODE",
            "message": (
                "Yêu cầu duyệt biên lai hoặc đổi trả/hoàn tiền bắt buộc phải có "
                "mã đơn hàng hợp lệ (DH-xxxx)."
            ),
        }

    norm_discount: int | None = None
    if requested_discount_pct is not None:
        if isinstance(requested_discount_pct, bool) or (
            isinstance(requested_discount_pct, float)
            and not requested_discount_pct.is_integer()
        ):
            return None, {
                "ok": False,
                "error": "INVALID_DISCOUNT_PCT",
                "message": "Mức chiết khấu đề xuất phải là số nguyên phần trăm hợp lệ.",
            }
        try:
            norm_discount = int(requested_discount_pct)
        except (ValueError, TypeError):
            return None, {
                "ok": False,
                "error": "INVALID_DISCOUNT_PCT",
                "message": "Mức chiết khấu đề xuất phải là số nguyên phần trăm hợp lệ.",
            }

    if norm_kind == "b2b_discount":
        if norm_discount is None:
            return None, {
                "ok": False,
                "error": "MISSING_DISCOUNT_PCT",
                "message": (
                    "Vui lòng nêu rõ mức chiết khấu sỉ (%) cần chủ shop phê duyệt "
                    f"(từ {MIN_B2B_APPROVAL_DISCOUNT_PCT}% đến {MAX_B2B_APPROVAL_DISCOUNT_PCT}%)."
                ),
            }
        if (
            norm_discount < MIN_B2B_APPROVAL_DISCOUNT_PCT
            or norm_discount > MAX_B2B_APPROVAL_DISCOUNT_PCT
        ):
            return None, {
                "ok": False,
                "error": "INVALID_DISCOUNT_PCT",
                "message": (
                    f"Chiết khấu sỉ cần chủ shop duyệt phải nằm trong khoảng "
                    f"{MIN_B2B_APPROVAL_DISCOUNT_PCT}% đến {MAX_B2B_APPROVAL_DISCOUNT_PCT}% "
                    "(mức từ 10% trở xuống không cần tạo phiếu duyệt)."
                ),
            }
    elif norm_discount is not None and (
        norm_discount < 1 or norm_discount > MAX_B2B_APPROVAL_DISCOUNT_PCT
    ):
        return None, {
            "ok": False,
            "error": "INVALID_DISCOUNT_PCT",
            "message": (
                f"Mức chiết khấu đề xuất phải nằm trong khoảng "
                f"1% đến {MAX_B2B_APPROVAL_DISCOUNT_PCT}%."
            ),
        }

    priority = "high" if norm_kind == "receipt_review" else "normal"
    return (
        ApprovalRequestInput(
            approval_kind=norm_kind,
            summary=str(summary).strip(),
            order_code=norm_order_code,
            requested_discount_pct=norm_discount,
            priority=priority,
        ),
        None,
    )
