import re
from dataclasses import dataclass
from typing import Any, Literal

from app.services.aftersale_core import normalize_order_code

APPROVAL_CODE_RE = re.compile(r"^AP-\d{4,}$")
AWAITING_APPROVAL_STATUSES = ("pending", "open")
VALID_APPROVAL_STATUSES = {"pending", "open", "approved", "rejected"}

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


def prepare_approval_request(
    kind: str | None,
    summary: str | None,
    order_code: str | None = None,
    requested_discount_pct: int | None = None,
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

    if summary is None or not summary.strip():
        return None, {
            "ok": False,
            "error": "MISSING_SUMMARY",
            "message": "Vui lòng mô tả rõ lý do cần chủ shop phê duyệt ạ.",
        }

    norm_order_code: str | None = None
    if order_code is not None and order_code.strip():
        cleaned_order = order_code.strip()
        if cleaned_order.lower() not in {"null", "none", "n/a"}:
            norm_order_code = normalize_order_code(cleaned_order)
            if norm_order_code is None:
                return None, {
                    "ok": False,
                    "error": "INVALID_ORDER_CODE",
                    "message": "Mã đơn hàng chưa đúng định dạng DH-xxxx.",
                }

    norm_discount: int | None = None
    if requested_discount_pct is not None:
        norm_discount = int(requested_discount_pct)
        if norm_discount <= 0 or norm_discount > 100:
            return None, {
                "ok": False,
                "error": "INVALID_DISCOUNT_PCT",
                "message": "Mức chiết khấu đề xuất phải nằm trong khoảng 1% đến 100%.",
            }

    priority = "high" if norm_kind == "receipt_review" else "normal"
    return (
        ApprovalRequestInput(
            approval_kind=norm_kind,
            summary=summary.strip(),
            order_code=norm_order_code,
            requested_discount_pct=norm_discount,
            priority=priority,
        ),
        None,
    )
