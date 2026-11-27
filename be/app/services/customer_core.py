import re
import unicodedata
from dataclasses import dataclass
from typing import Any

DEFAULT_CUSTOMER_NAME = "Khách hàng"
VN_PHONE_RE = re.compile(r"^0[35789]\d{8}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_NULL_STRINGS = {"null", "none", "n/a"}
RETAIL_ALIASES = {"retail", "b2c", "ca nhan", "cá nhân", "le", "lẻ"}
B2B_ALIASES = {
    "b2b",
    "company",
    "enterprise",
    "doanh nghiep",
    "doanh nghiệp",
    "cong ty",
    "công ty",
    "si",
    "sỉ",
    "hot b2b",
    "hot_b2b",
}


@dataclass(frozen=True)
class CustomerUpsertData:
    phone: str
    name: str | None
    email: str | None
    customer_type: str | None
    profile_patch: dict[str, Any]


def sanitize_single_line_text(
    raw: Any,
    *,
    max_length: int = 500,
    neutralize_brackets: bool = True,
) -> str | None:
    """Chuẩn hóa NFKC, loại bỏ ký tự điều khiển, gộp xuống dòng về 1 khoảng trắng
    và tùy chọn khử ngoặc vuông `[...]` để chống chèn khối giả vào SystemMessage."""
    if raw is None:
        return None
    normalized = unicodedata.normalize("NFKC", str(raw))
    without_ctrl = "".join(
        " " if ch.isspace() else ch
        for ch in normalized
        if ch.isspace() or unicodedata.category(ch)[0] != "C"
    )
    cleaned = " ".join(without_ctrl.split())
    if neutralize_brackets:
        cleaned = cleaned.replace("[", "(").replace("]", ")")
    cleaned = cleaned[:max_length].strip()
    return cleaned or None


def _clean_opt_str(
    raw: Any,
    *,
    max_length: int = 500,
    neutralize_brackets: bool = False,
) -> str | None:
    cleaned = sanitize_single_line_text(
        raw, max_length=max_length, neutralize_brackets=neutralize_brackets
    )
    if cleaned is None or cleaned.lower() in _NULL_STRINGS:
        return None
    return cleaned


def normalize_vn_phone(raw: str | None) -> str | None:
    """Chuẩn hóa SĐT di động Việt Nam 10 số về dạng 0xxxxxxxxx."""
    if not raw or not raw.strip():
        return None
    cleaned = re.sub(r"[\s.\-()]", "", raw.strip())
    if cleaned.startswith("+84"):
        cleaned = f"0{cleaned[3:]}"
    elif cleaned.startswith("84") and len(cleaned) == 11:
        cleaned = f"0{cleaned[2:]}"
    if not VN_PHONE_RE.match(cleaned):
        return None
    return cleaned


def normalize_customer_type(raw: str | None) -> str | None:
    """Chuẩn hóa loại khách hàng về 'retail' hoặc 'b2b'."""
    cleaned_raw = _clean_opt_str(raw)
    if cleaned_raw is None:
        return None
    cleaned = " ".join(cleaned_raw.lower().split())
    if cleaned in RETAIL_ALIASES:
        return "retail"
    if cleaned in B2B_ALIASES:
        return "b2b"
    raise ValueError(f"Unsupported customer_type: {raw}")


def prepare_customer_upsert(
    phone: str | None,
    name: str | None = None,
    device: str | None = None,
    budget: Any = None,
    customer_type: str | None = None,
    email: str | None = None,
    company: str | None = None,
    tax_id: str | None = None,
    address: str | None = None,
    notes: str | None = None,
) -> tuple[CustomerUpsertData | None, dict[str, Any] | None]:
    """Validate và chuẩn hóa dữ liệu đầu vào trước khi upsert bảng customers."""
    clean_phone_raw = _clean_opt_str(phone)
    if clean_phone_raw is None:
        return None, {
            "ok": False,
            "error": "MISSING_PHONE",
            "message": "Anh/chị vui lòng cung cấp số điện thoại để em lưu và tra cứu hồ sơ ạ.",
        }

    normalized_phone = normalize_vn_phone(clean_phone_raw)
    if normalized_phone is None:
        return None, {
            "ok": False,
            "error": "INVALID_PHONE",
            "message": "Số điện thoại chưa đúng định dạng 10 số Việt Nam (vd 0901234567).",
        }

    norm_budget: int | None = None
    if budget is not None and not (isinstance(budget, str) and _clean_opt_str(budget) is None):
        if isinstance(budget, bool) or (
            isinstance(budget, float) and not budget.is_integer()
        ):
            return None, {
                "ok": False,
                "error": "INVALID_BUDGET",
                "message": "Ngân sách dự kiến cần là số nguyên VND lớn hơn 0đ ạ.",
            }
        try:
            norm_budget = int(budget)
        except (ValueError, TypeError):
            return None, {
                "ok": False,
                "error": "INVALID_BUDGET",
                "message": "Ngân sách dự kiến cần là số nguyên VND lớn hơn 0đ ạ.",
            }
        if norm_budget <= 0:
            return None, {
                "ok": False,
                "error": "INVALID_BUDGET",
                "message": "Ngân sách dự kiến cần lớn hơn 0đ ạ.",
            }

    clean_email = _clean_opt_str(email)
    if clean_email is not None and not EMAIL_RE.match(clean_email):
        return None, {
            "ok": False,
            "error": "INVALID_EMAIL",
            "message": "Địa chỉ email chưa đúng định dạng, anh/chị kiểm tra lại giúp em ạ.",
        }

    try:
        resolved_type = normalize_customer_type(customer_type)
    except ValueError:
        return None, {
            "ok": False,
            "error": "INVALID_CUSTOMER_TYPE",
            "message": "Loại khách hàng chỉ hỗ trợ khách lẻ (retail) hoặc doanh nghiệp (b2b).",
        }

    clean_name = _clean_opt_str(name, max_length=120, neutralize_brackets=True)
    clean_device = _clean_opt_str(device, max_length=255, neutralize_brackets=True)
    clean_company = _clean_opt_str(company, max_length=255, neutralize_brackets=True)
    clean_tax_id = _clean_opt_str(tax_id, max_length=32, neutralize_brackets=True)
    clean_address = _clean_opt_str(address, max_length=500, neutralize_brackets=True)
    clean_notes = _clean_opt_str(notes, max_length=500, neutralize_brackets=True)

    profile_patch: dict[str, Any] = {}
    if clean_device is not None:
        profile_patch["device"] = clean_device
    if norm_budget is not None:
        profile_patch["budget"] = norm_budget
    if clean_company is not None:
        profile_patch["company"] = clean_company
    if clean_tax_id is not None:
        profile_patch["tax_id"] = clean_tax_id
    if clean_address is not None:
        profile_patch["address"] = clean_address
    if clean_notes is not None:
        profile_patch["notes"] = clean_notes

    if resolved_type is None and (clean_company is not None or clean_tax_id is not None):
        resolved_type = "b2b"

    return (
        CustomerUpsertData(
            phone=normalized_phone,
            name=clean_name,
            email=clean_email,
            customer_type=resolved_type,
            profile_patch=profile_patch,
        ),
        None,
    )
