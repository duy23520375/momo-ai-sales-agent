import calendar
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app.services.customer_core import normalize_vn_phone

ORDER_CODE_RE = re.compile(r"^DH-\d{4,}$")
TICKET_CODE_RE = re.compile(r"^BH-\d{4,}$")
EXCHANGE_WINDOW_DAYS = 7
_NULL_STRINGS = {"null", "none", "n/a"}

PRIORITY_RANK = {
    "low": 0,
    "normal": 1,
    "high": 2,
    "urgent": 3,
}

PRIORITY_ALIASES = {
    "low": "low",
    "thấp": "low",
    "thap": "low",
    "normal": "normal",
    "bình thường": "normal",
    "binh thuong": "normal",
    "medium": "normal",
    "high": "high",
    "cao": "high",
    "urgent": "urgent",
    "khẩn cấp": "urgent",
    "khan cap": "urgent",
    "khẩn": "urgent",
    "khan": "urgent",
}


@dataclass(frozen=True)
class OrderLookupInput:
    order_code: str
    phone: str


@dataclass(frozen=True)
class TicketUpsertInput:
    summary: str
    priority: str
    order_code: str | None
    existing_ticket_code: str | None
    phone: str | None = None


def _clean_opt_str(raw: Any) -> str | None:
    if raw is None:
        return None
    cleaned = str(raw).strip()
    if not cleaned or cleaned.lower() in _NULL_STRINGS:
        return None
    return cleaned


def normalize_order_code(raw: str | None) -> str | None:
    """Chuẩn hóa mã đơn hàng dạng DH-xxxx."""
    if not raw or not raw.strip():
        return None
    cleaned = raw.strip().upper()
    return cleaned if ORDER_CODE_RE.match(cleaned) else None


def normalize_ticket_code(raw: str | None) -> str | None:
    """Chuẩn hóa mã phiếu bảo hành dạng BH-xxxx."""
    if not raw or not raw.strip():
        return None
    cleaned = raw.strip().upper()
    return cleaned if TICKET_CODE_RE.match(cleaned) else None


def normalize_priority(raw: str | None) -> str:
    """Chuẩn hóa mức độ ưu tiên về low | normal | high | urgent."""
    if raw is None or not raw.strip():
        return "normal"
    cleaned = " ".join(raw.strip().lower().split())
    if cleaned not in PRIORITY_ALIASES:
        raise ValueError(f"Unsupported priority: {raw}")
    return PRIORITY_ALIASES[cleaned]


def merge_priority(current: str, incoming: str) -> str:
    """Giữ mức ưu tiên cao hơn khi gộp thêm thông tin vào phiếu đang mở."""
    curr_norm = current if current in PRIORITY_RANK else "normal"
    inc_norm = incoming if incoming in PRIORITY_RANK else "normal"
    return inc_norm if PRIORITY_RANK[inc_norm] > PRIORITY_RANK[curr_norm] else curr_norm


def format_ticket_code(ticket_id: int) -> str:
    """Định dạng mã phiếu bảo hành BH-xxxx từ id tự tăng."""
    return f"BH-{int(ticket_id):04d}"


def add_months(dt: datetime, months: int) -> datetime:
    """Cộng thêm số tháng vào mốc thời gian, giữ nguyên cuối tháng hợp lệ."""
    base = dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    month_index = base.month - 1 + max(0, int(months))
    year = base.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return base.replace(year=year, month=month, day=min(base.day, last_day))


def compute_warranty_status(
    purchased_at: datetime,
    warranty_months: int,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Tính hạn bảo hành còn lại và điều kiện đổi mới 1-1 trong 7 ngày đầu."""
    purchased_dt = purchased_at if purchased_at.tzinfo is not None else purchased_at.replace(
        tzinfo=UTC
    )
    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)

    months = max(0, int(warranty_months))
    expires_at = add_months(purchased_dt, months)
    remaining_seconds = (expires_at - ref_now).total_seconds()
    in_warranty = remaining_seconds > 0
    remaining_days = max(0, math.ceil(remaining_seconds / 86400)) if in_warranty else 0
    exchange_eligible = (
        purchased_dt <= ref_now
        and (ref_now - purchased_dt) <= timedelta(days=EXCHANGE_WINDOW_DAYS)
    )
    return {
        "warranty_months": months,
        "warranty_expires_at": expires_at.isoformat(),
        "in_warranty": in_warranty,
        "warranty_remaining_days": remaining_days,
        "exchange_1to1_eligible": exchange_eligible,
    }


def prepare_order_lookup(
    order_code: str | None,
    phone: str | None,
) -> tuple[OrderLookupInput | None, dict[str, Any] | None]:
    """Validate mã đơn hàng và SĐT trước khi tra cứu đơn."""
    norm_code = normalize_order_code(order_code)
    if norm_code is None:
        return None, {
            "ok": False,
            "error": "INVALID_ORDER_CODE",
            "message": "Anh/chị vui lòng cung cấp đúng mã đơn hàng dạng DH-xxxx ạ.",
        }

    if phone is None or not phone.strip():
        return None, {
            "ok": False,
            "error": "MISSING_PHONE",
            "message": "Để bảo mật thông tin đơn hàng, anh/chị cho em xin SĐT đặt hàng nhé.",
        }

    norm_phone = normalize_vn_phone(phone)
    if norm_phone is None:
        return None, {
            "ok": False,
            "error": "INVALID_PHONE",
            "message": "Số điện thoại chưa đúng định dạng 10 số Việt Nam (vd 0901234567).",
        }

    return OrderLookupInput(order_code=norm_code, phone=norm_phone), None


def prepare_ticket_upsert(
    summary: str | None,
    priority: str | None = "normal",
    order_code: str | None = None,
    existing_ticket_code: str | None = None,
    phone: str | None = None,
) -> tuple[TicketUpsertInput | None, dict[str, Any] | None]:
    """Validate và chuẩn hóa dữ liệu đầu vào trước khi tạo/gộp phiếu bảo hành."""
    clean_summary = _clean_opt_str(summary)
    if clean_summary is None:
        return None, {
            "ok": False,
            "error": "MISSING_SUMMARY",
            "message": "Anh/chị mô tả ngắn gọn tình trạng lỗi để em ghi nhận vào phiếu nhé.",
        }

    try:
        norm_priority = normalize_priority(priority)
    except ValueError:
        return None, {
            "ok": False,
            "error": "INVALID_PRIORITY",
            "message": "Mức ưu tiên chỉ hỗ trợ: low, normal, high hoặc urgent.",
        }

    clean_order = _clean_opt_str(order_code)
    norm_order_code: str | None = None
    if clean_order is not None:
        norm_order_code = normalize_order_code(clean_order)
        if norm_order_code is None:
            return None, {
                "ok": False,
                "error": "INVALID_ORDER_CODE",
                "message": "Mã đơn hàng chưa đúng định dạng DH-xxxx.",
            }

    clean_ticket = _clean_opt_str(existing_ticket_code)
    norm_ticket_code: str | None = None
    if clean_ticket is not None:
        norm_ticket_code = normalize_ticket_code(clean_ticket)
        if norm_ticket_code is None:
            return None, {
                "ok": False,
                "error": "INVALID_TICKET_CODE",
                "message": "Mã phiếu bảo hành chưa đúng định dạng BH-xxxx.",
            }

    clean_phone = _clean_opt_str(phone)
    norm_phone: str | None = None
    if norm_order_code is not None or norm_ticket_code is not None:
        if clean_phone is None:
            return None, {
                "ok": False,
                "error": "MISSING_PHONE",
                "message": (
                    "Để bảo mật phiếu bảo hành và đơn hàng, "
                    "anh/chị cho em xin SĐT đặt hàng nhé."
                ),
            }
        norm_phone = normalize_vn_phone(clean_phone)
        if norm_phone is None:
            return None, {
                "ok": False,
                "error": "INVALID_PHONE",
                "message": "Số điện thoại chưa đúng định dạng 10 số Việt Nam (vd 0901234567).",
            }
    elif clean_phone is not None:
        norm_phone = normalize_vn_phone(clean_phone)
        if norm_phone is None:
            return None, {
                "ok": False,
                "error": "INVALID_PHONE",
                "message": "Số điện thoại chưa đúng định dạng 10 số Việt Nam (vd 0901234567).",
            }

    return (
        TicketUpsertInput(
            summary=clean_summary,
            priority=norm_priority,
            order_code=norm_order_code,
            existing_ticket_code=norm_ticket_code,
            phone=norm_phone,
        ),
        None,
    )
