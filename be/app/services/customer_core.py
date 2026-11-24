import re
from dataclasses import dataclass
from typing import Any

DEFAULT_CUSTOMER_NAME = "Khách hàng"
VN_PHONE_RE = re.compile(r"^0[35789]\d{8}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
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
    if raw is None or not raw.strip():
        return None
    cleaned = " ".join(raw.strip().lower().split())
    if cleaned in RETAIL_ALIASES:
        return "retail"
    if cleaned in B2B_ALIASES:
        return "b2b"
    raise ValueError(f"Unsupported customer_type: {raw}")


def prepare_customer_upsert(
    phone: str | None,
    name: str | None = None,
    device: str | None = None,
    budget: int | None = None,
    customer_type: str | None = None,
    email: str | None = None,
    company: str | None = None,
    notes: str | None = None,
) -> tuple[CustomerUpsertData | None, dict[str, Any] | None]:
    """Validate và chuẩn hóa dữ liệu đầu vào trước khi upsert bảng customers."""
    if phone is None or not phone.strip():
        return None, {
            "ok": False,
            "error": "MISSING_PHONE",
            "message": "Anh/chị vui lòng cung cấp số điện thoại để em lưu và tra cứu hồ sơ ạ.",
        }

    normalized_phone = normalize_vn_phone(phone)
    if normalized_phone is None:
        return None, {
            "ok": False,
            "error": "INVALID_PHONE",
            "message": "Số điện thoại chưa đúng định dạng 10 số Việt Nam (vd 0901234567).",
        }

    if budget is not None and budget <= 0:
        return None, {
            "ok": False,
            "error": "INVALID_BUDGET",
            "message": "Ngân sách dự kiến cần lớn hơn 0đ ạ.",
        }

    clean_email = email.strip() if email and email.strip() else None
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

    clean_name = name.strip() if name and name.strip() else None
    clean_device = device.strip() if device and device.strip() else None
    clean_company = company.strip() if company and company.strip() else None
    clean_notes = notes.strip() if notes and notes.strip() else None

    profile_patch: dict[str, Any] = {}
    if clean_device is not None:
        profile_patch["device"] = clean_device
    if budget is not None:
        profile_patch["budget"] = int(budget)
    if clean_company is not None:
        profile_patch["company"] = clean_company
    if clean_notes is not None:
        profile_patch["notes"] = clean_notes

    if resolved_type is None and clean_company is not None:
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
