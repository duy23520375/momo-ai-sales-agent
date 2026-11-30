import re
from typing import Any
from urllib.parse import quote, urlsplit

from app.config import settings

TRANSFER_UNAVAILABLE = (
    "Thông tin chuyển khoản đang được cập nhật. Vui lòng chờ shop thông báo trước khi thanh toán."
)
DEMO_TRANSFER_NOTICE = "Thông tin thanh toán. Vui lòng chuyển tiền."


def payment_setup_available() -> bool:
    bank_id = settings.shop_bank_id.strip()
    account_no = settings.shop_account_no.strip()
    account_name = settings.shop_account_name.strip()
    return bool(
        re.fullmatch(r"[A-Za-z0-9]+", bank_id)
        and re.fullmatch(r"[0-9]+", account_no)
        and account_name
        and (settings.allow_demo_vietqr or (
            account_no.strip("0") and account_name.casefold() != "techdesk demo"
        ))
    )


def has_transfer_details(artifact: dict[str, Any]) -> bool:
    url = artifact.get("url")
    if not isinstance(url, str) or not url:
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and parts.hostname == "img.vietqr.io" and not (
        artifact.get("is_demo") is True
        or re.search(r"-0+-", parts.path)
        or re.fullmatch(r"0+", str(artifact.get("account_no", "")).strip())
        or str(artifact.get("account_name", "")).strip().casefold() == "techdesk demo"
    )


def payment_qr_artifact(total: int, order_code: str) -> dict[str, Any]:
    artifact = {"type": "qr", "order_code": order_code, "amount": total, "url": ""}
    if payment_setup_available():
        bank_id = settings.shop_bank_id.strip()
        account_no = settings.shop_account_no.strip()
        account_name = settings.shop_account_name.strip()
        artifact.update(
            url=build_vietqr_url(total, order_code, bank_id, account_no, account_name),
            bank_id=bank_id, account_no=account_no, account_name=account_name, add_info=order_code,
        )
        if not has_transfer_details(artifact):
            artifact["is_demo"] = True
    return artifact


def checkout_payment_message(
    order_code: str, total: int, *, available: bool, is_demo: bool = False,
) -> str:
    amount = f"{total:,}".replace(",", ".")
    instruction = (
        "Anh/chị vui lòng quét mã VietQR trong cuộc trò chuyện và giữ nguyên nội dung chuyển khoản "
        f"{order_code}. "
        "Shop sẽ đối chiếu giao dịch trước khi xử lý đơn."
        if available else TRANSFER_UNAVAILABLE
    )
    if is_demo:
        instruction = DEMO_TRANSFER_NOTICE
    return f"Dạ đơn **{order_code}** đã được tạo. Tổng thanh toán **{amount}₫**. {instruction}"


def build_vietqr_url(
    amount: int,
    add_info: str,
    bank_id: str,
    account_no: str,
    account_name: str,
) -> str:
    safe_info = quote(add_info.strip(), safe="")
    safe_name = quote(account_name.strip(), safe="")
    return (
        f"https://img.vietqr.io/image/{bank_id}-{account_no}-compact2.png"
        f"?amount={int(amount)}&addInfo={safe_info}&accountName={safe_name}"
    )
