import re
from dataclasses import dataclass
from typing import Any

from app.services.customer_core import normalize_vn_phone

AMOUNT_RE = re.compile(
    r"(?<!\d)(\d{1,3}(?:[.,]\d{3})+|\d{4,})\s*(?:đồng|vnđ|vnd|đ|₫)(?![A-Za-zÀ-ỹ0-9_])",
    re.IGNORECASE,
)
_CAPITALIZED_STREET_AFTER_DONG_RE = re.compile(
    r"^\s+[A-ZĐÀÁẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬÈÉẺẼẸÊẾỀỂỄỆÌÍỈĨỊÒÓỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÙÚỦŨỤƯỨỪỬỮỰỲÝỶỸỴ]"
)
_STREET_ABBREV_D_RE = re.compile(r"\s+Đ$")


def is_non_currency_address_token(full_text: str, match: re.Match[str]) -> bool:
    """Phân biệt tên đường ('1000 Đồng Khởi', '1.000 Đ. Nguyễn Văn Linh') với đơn vị tiền tệ."""
    text = match.group(0)
    end = match.end()
    if _STREET_ABBREV_D_RE.search(text) and end < len(full_text) and full_text[end] == ".":
        return True
    if text.endswith("Đồng") and _CAPITALIZED_STREET_AFTER_DONG_RE.match(full_text[end:]):
        return True
    return False
_PHONE_CANDIDATE_RE = re.compile(
    r"(?<!\d)(?:\+?84|0)[.\-\s()]*(?:3|5|7|8|9)(?:[.\-\s()]*\d){8}(?!\d)"
)
_MILLION_SHORTHAND_RE = re.compile(
    r"(?<![\dA-Za-zÀ-ỹ])"
    r"(?:(\d{1,3})\s*(?:triệu|tr)\s*(\d{1,2})"
    r"|(\d+(?:[.,]\d+)?)\s*(?:triệu|tr)(?:\s+(rưỡi))?)"
    r"(?![\dA-Za-zÀ-ỹ])",
    re.IGNORECASE,
)
_THOUSAND_SHORTHAND_RE = re.compile(
    r"(?<![\dA-Za-zÀ-ỹ])(\d+(?:[.,]\d+)?)\s*(k|nghìn|ngàn)(?![A-Za-zÀ-ỹ0-9_])",
    re.IGNORECASE,
)
_BUDGET_PREFIX_CLEAN_RE = re.compile(
    r"\b(?:tầm|mức|khoảng|ngân\s+sách|dưới|trên|quanh)\s+giá\b",
    re.IGNORECASE,
)
_BUDGET_DELIMITER_RE = re.compile(
    r"(?:,|\b(?:hơn|dưới|trên|vượt|so\s+với|ngân\s+sách|tầm|khoảng)\b)",
    re.IGNORECASE,
)
_PRICE_KEYWORD_RE = re.compile(
    r"\b(?:giá|giảm\s+(?:còn|xuống)|khuyến\s+mãi|ưu\s+đãi|"
    r"tổng(?:\s+(?:đơn|tiền|cộng|thanh\s+toán))?|thành\s+tiền|tạm\s+tính|"
    r"góp|mỗi\s+(?:tháng|kỳ))\b",
    re.IGNORECASE,
)
SKU_RE = re.compile(r"\b[A-Za-z]{2,4}-\d{3}\b")
_NON_SKU_PREFIXES = frozenset({"TU", "SO", "MA", "CA", "DO", "LA", "VA", "CO"})
CODE_RE = re.compile(r"\b(?:DH|BH|AP)-\d{4,}\b", re.IGNORECASE)

ORDER_CLAIM_RE = re.compile(r"đã\s+(?:tạo|lên|chốt)\s+đơn", re.IGNORECASE)
TICKET_CLAIM_RE = re.compile(r"đã\s+(?:tạo|mở|ghi\s+nhận)\s+phiếu", re.IGNORECASE)
PAYMENT_CLAIM_RE = re.compile(
    r"(?:đã\s+nhận\s+được|đã\s+xác\s+nhận)\s+thanh\s+toán|thanh\s+toán\s+thành\s+công"
    r"|đã\s+nhận\s+(?:được\s+|đủ\s+)+(?:tiền|chuyển\s+khoản|khoản|thanh\s+toán"
    r"|\d[\d.,]*\s*(?:đồng|đ|₫|vnđ|vnd|k|nghìn|ngàn|triệu|tr)(?![A-Za-zÀ-ỹ0-9_]))"
    r"|tiền\s+đã\s+về",
    re.IGNORECASE,
)
_CLAIM_QUALIFIER_RE = re.compile(r"\b(?:chưa|khi|nếu|lúc|hễ)\b", re.IGNORECASE)
_CLAIM_QUALIFIER_WINDOW_WORDS = 3


def _has_payment_claim(reply: str) -> bool:
    for m in PAYMENT_CLAIM_RE.finditer(reply):
        clause = re.split(r"[.,;:!?\n]", reply[: m.start()])[-1]
        preceding = " ".join(clause.split()[-_CLAIM_QUALIFIER_WINDOW_WORDS:])
        if not _CLAIM_QUALIFIER_RE.search(preceding):
            return True
    return False


@dataclass(frozen=True)
class Violation:
    code: str
    hint: str


@dataclass(frozen=True)
class ToolRecord:
    name: str
    ok: bool
    output: dict[str, Any]


_IGNORED_GROUND_TRUTH_KEYS = frozenset(
    {
        "url",
        "vietqr_url",
        "image_url",
        "bank_id",
        "account_no",
        "account_name",
        "warnings",
        "error",
        "risk_reason",
    }
)


def _collect_ints_and_strings(value: Any, ints_out: set[int], strings_out: list[str]) -> None:
    if isinstance(value, bool):
        return
    if isinstance(value, int):
        ints_out.add(value)
        return
    if isinstance(value, str):
        strings_out.append(value)
        return
    if isinstance(value, dict):
        for k, v in value.items():
            if k in _IGNORED_GROUND_TRUTH_KEYS:
                continue
            _collect_ints_and_strings(v, ints_out, strings_out)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _collect_ints_and_strings(item, ints_out, strings_out)


def _extract_ground_truth(records: list[ToolRecord]) -> tuple[set[int], str]:
    ints: set[int] = set()
    strings: list[str] = []
    for rec in records:
        if rec.ok:
            _collect_ints_and_strings(rec.output, ints, strings)
        elif isinstance(rec.output, dict) and isinstance(rec.output.get("related"), list):
            # Allow structured in-stock alternative suggestions returned on stock failure.
            _collect_ints_and_strings(rec.output["related"], ints, strings)
    return ints, "\n".join(strings)


def extract_vn_phones(text: str) -> set[str]:
    """Trích xuất và chuẩn hóa SĐT di động Việt Nam trong văn bản."""
    phones: set[str] = set()
    for match in _PHONE_CANDIDATE_RE.finditer(text or ""):
        norm = normalize_vn_phone(match.group(0))
        if norm is not None:
            phones.add(norm)
    return phones


def _parse_million_match(match: re.Match[str]) -> int | None:
    tr_whole, tr_tail, num_str, half = match.groups()
    if tr_whole is not None and tr_tail is not None:
        return int(tr_whole) * 1_000_000 + int(tr_tail) * (10 ** max(0, 6 - len(tr_tail)))
    if num_str is not None:
        base = float(num_str.replace(",", "."))
        val = int(round(base * 1_000_000))
        if half and "." not in num_str and "," not in num_str:
            val += 500_000
        return val
    return None


def _parse_thousand_match(match: re.Match[str], *, strict_reply_k: bool = False) -> int | None:
    raw_num, unit = match.group(1), match.group(2)
    base = float(raw_num.replace(",", "."))
    # Trong lời đáp của trợ lý, "2K"/"4K"/"8K" là độ phân giải màn hình/webcam;
    # tiền tệ viết tắt bằng "k" luôn >= 10k (10.000₫).
    if strict_reply_k and unit.lower() == "k" and base < 10:
        return None
    val = int(round(base * 1_000))
    return val if val > 0 else None


def extract_user_amounts_vnd(text: str) -> set[int]:
    """Trích xuất các mốc ngân sách / số tiền VND (vd 1.200.000đ, 1.500.000 đồng, 1tr8, 850k)."""
    amounts: set[int] = set()
    content = text or ""
    for match in AMOUNT_RE.finditer(content):
        if match.group(0).endswith("Đồng") and _CAPITALIZED_STREET_AFTER_DONG_RE.match(
            content[match.end() :]
        ):
            continue
        amounts.add(int(match.group(1).replace(".", "").replace(",", "")))
    for match in _MILLION_SHORTHAND_RE.finditer(content):
        val = _parse_million_match(match)
        if val is not None and val > 0:
            amounts.add(val)
    for match in _THOUSAND_SHORTHAND_RE.finditer(content):
        val = _parse_thousand_match(match, strict_reply_k=False)
        if val is not None:
            amounts.add(val)
    return amounts


def _is_safe_user_budget_echo(reply: str, amount_start: int) -> bool:
    clause = re.split(r"[.;:!?\n()]", reply[:amount_start])[-1]
    cleaned = _BUDGET_PREFIX_CLEAN_RE.sub(" ", clause)
    tail = _BUDGET_DELIMITER_RE.split(cleaned)[-1]
    return not _PRICE_KEYWORD_RE.search(tail)


def _extract_sku_tokens(text: str) -> list[str]:
    out: list[str] = []
    for raw in SKU_RE.findall(text):
        prefix = raw.split("-", 1)[0]
        if prefix != prefix.upper() and prefix.upper() in _NON_SKU_PREFIXES:
            continue
        out.append(raw.upper())
    return out


def check_amounts_grounded(
    reply: str,
    records: list[ToolRecord],
    user_amounts: set[int] | None = None,
    verified_amounts: set[int] | None = None,
) -> Violation | None:
    allowed_ints, joined_strings = _extract_ground_truth(records)
    extra_ints = extract_user_amounts_vnd(joined_strings) | (verified_amounts or set())
    allowed_ints = allowed_ints | extra_ints
    budget_amounts = user_amounts or set()

    for m in AMOUNT_RE.finditer(reply):
        if is_non_currency_address_token(reply, m):
            continue
        raw_num = m.group(1)
        normalized = int(raw_num.replace(".", "").replace(",", ""))
        whole_num_in_text = bool(
            re.search(rf"(?<!\d){re.escape(raw_num)}(?!\d)", joined_strings)
        )
        if normalized in allowed_ints or whole_num_in_text:
            continue
        if normalized in budget_amounts and _is_safe_user_budget_echo(reply, m.start()):
            continue
        return Violation(
            code="ungrounded_amount",
            hint=(
                f"Số tiền '{m.group(0)}' chưa có trong kết quả tool của lượt này. "
                "Hãy gọi search_products, search_faq hoặc calculate_quote để lấy số tiền thật."
            ),
        )

    for m in _MILLION_SHORTHAND_RE.finditer(reply):
        val = _parse_million_match(m)
        if val is None or val <= 0:
            continue
        if val in allowed_ints:
            continue
        if val in budget_amounts and _is_safe_user_budget_echo(reply, m.start()):
            continue
        return Violation(
            code="ungrounded_amount",
            hint=(
                f"Số tiền '{m.group(0)}' chưa có trong kết quả tool của lượt này. "
                "Hãy gọi search_products, search_faq hoặc calculate_quote để lấy số tiền thật."
            ),
        )

    for m in _THOUSAND_SHORTHAND_RE.finditer(reply):
        val = _parse_thousand_match(m, strict_reply_k=True)
        if val is None:
            continue
        if val in allowed_ints:
            continue
        if val in budget_amounts and _is_safe_user_budget_echo(reply, m.start()):
            continue
        return Violation(
            code="ungrounded_amount",
            hint=(
                f"Số tiền '{m.group(0)}' chưa có trong kết quả tool của lượt này. "
                "Hãy gọi search_products, search_faq hoặc calculate_quote để lấy số tiền thật."
            ),
        )

    return None


def check_sku_grounded(reply: str, records: list[ToolRecord]) -> Violation | None:
    _, joined_strings = _extract_ground_truth(records)
    known_skus = set(_extract_sku_tokens(joined_strings))
    for sku in _extract_sku_tokens(reply):
        if sku not in known_skus:
            return Violation(
                code="unknown_sku",
                hint=(
                    f"Mã SKU '{sku}' không xuất hiện trong kết quả tool lượt này. "
                    "Chỉ được nhắc mã SKU do search_products hoặc calculate_quote trả về."
                ),
            )
    return None


def check_action_claims(
    reply: str,
    records: list[ToolRecord],
    user_codes: set[str] | None = None,
    session_records: list[ToolRecord] | None = None,
    verified_paid_orders: set[str] | None = None,
    verified_unpaid_orders: set[str] | None = None,
) -> Violation | None:
    ok_records = [r for r in records if r.ok]
    _, joined_strings = _extract_ground_truth(records)
    prior_ok_records = [r for r in (session_records or []) if r.ok]
    _, prior_joined = _extract_ground_truth(prior_ok_records)
    known_codes = (
        {c.upper() for c in CODE_RE.findall(joined_strings)}
        | {c.upper() for c in CODE_RE.findall(prior_joined)}
        | {c.upper() for c in (user_codes or set())}
    )

    if ORDER_CLAIM_RE.search(reply) and not any(
        r.name == "create_order_with_qr" for r in ok_records
    ):
        return Violation(
            code="fabricated_action",
            hint=(
                "Không được nói đã tạo/lên/chốt đơn khi create_order_with_qr "
                "chưa chạy thành công trong lượt này."
            ),
        )

    has_ticket_action = any(r.name == "upsert_support_ticket" for r in ok_records) or any(
        (
            r.name == "verify_payment_receipt"
            and bool(r.output.get("approval_code"))
        )
        or (
            r.name == "request_owner_approval"
            and bool(r.output.get("code") or r.output.get("approval_code"))
        )
        for r in ok_records
    )
    if TICKET_CLAIM_RE.search(reply) and not has_ticket_action:
        return Violation(
            code="fabricated_action",
            hint=(
                "Không được nói đã tạo/mở/ghi nhận phiếu khi upsert_support_ticket "
                "chưa chạy thành công trong lượt này."
            ),
        )

    if _has_payment_claim(reply):
        paid_codes: set[str] = {c.upper() for c in (verified_paid_orders or set())}
        current_receipt_valid = False
        for r in ok_records:
            if r.name == "verify_payment_receipt" and r.output.get("risk_status") == "valid":
                current_receipt_valid = True
                if r.output.get("order_code"):
                    paid_codes.add(str(r.output["order_code"]).upper())
            elif (
                r.name == "verify_and_lookup_order"
                and isinstance(r.output.get("order"), dict)
                and r.output["order"].get("payment_status") == "paid"
                and r.output.get("order_code")
            ):
                paid_codes.add(str(r.output["order_code"]).upper())

        mentioned_dh = {c.upper() for c in CODE_RE.findall(reply) if c.upper().startswith("DH-")}
        if mentioned_dh:
            has_paid_proof = mentioned_dh.issubset(paid_codes) or (
                current_receipt_valid and not paid_codes
            )
        else:
            has_paid_proof = current_receipt_valid or (
                bool(paid_codes) and not bool(verified_unpaid_orders)
            )
        if not has_paid_proof:
            return Violation(
                code="fabricated_action",
                hint=(
                    "Không được xác nhận thanh toán thành công cho đơn chưa ở trạng thái "
                    "paid hoặc khi verify_payment_receipt chưa trả về valid."
                ),
            )

    for raw_code in CODE_RE.findall(reply):
        if raw_code.upper() not in known_codes:
            return Violation(
                code="fabricated_action",
                hint=(
                    f"Mã '{raw_code}' không có trong kết quả tool của lượt này. "
                    "Không được tự bịa mã đơn hàng, phiếu bảo hành hay yêu cầu duyệt."
                ),
            )

    return None


_RECEIPT_VALID_CLAIM_RE = re.compile(
    r"(?:biên\s+lai|bill|giao\s+dịch)\s+(?:đã\s+)?hợp\s+lệ",
    re.IGNORECASE,
)
_RECEIPT_NEGATION_RE = re.compile(r"\b(?:chưa|không|chờ|nghi|trùng|lệch|sai)\b", re.IGNORECASE)


def check_receipt_replay(reply: str, records: list[ToolRecord]) -> Violation | None:
    """Guardrail #4: chặn khẳng định biên lai hợp lệ nếu verify_payment_receipt báo rủi ro."""
    receipt_records = [r for r in records if r.ok and r.name == "verify_payment_receipt"]
    if not receipt_records:
        return None
    if any(r.output.get("risk_status") == "valid" for r in receipt_records):
        return None

    for match in _RECEIPT_VALID_CLAIM_RE.finditer(reply):
        clause = re.split(r"[.,;:!?\n]", reply[: match.start()])[-1]
        preceding = " ".join(clause.split()[-3:])
        if not _RECEIPT_NEGATION_RE.search(preceding):
            return Violation(
                code="replay_receipt",
                hint=(
                    "Kết quả verify_payment_receipt không phải valid. "
                    "Không được khẳng định biên lai hợp lệ hoặc đã thanh toán."
                ),
            )
    return None


def check_phone_grounded(
    reply: str,
    records: list[ToolRecord],
    user_phones: set[str] | None = None,
) -> Violation | None:
    """Guardrail #5: chặn tự bịa hoặc đoán số điện thoại không có trong tin nhắn/tool."""
    _, joined_strings = _extract_ground_truth(records)
    known_phones = extract_vn_phones(joined_strings) | (user_phones or set())
    for phone in extract_vn_phones(reply):
        if phone not in known_phones:
            return Violation(
                code="ungrounded_phone",
                hint=(
                    f"SĐT '{phone}' không có trong tin nhắn khách hay kết quả tool lượt này. "
                    "Tuyệt đối không tự bịa hoặc suy đoán số điện thoại."
                ),
            )
    return None


def run_guardrails(
    reply: str,
    records: list[ToolRecord],
    user_codes: set[str] | None = None,
    session_records: list[ToolRecord] | None = None,
    verified_paid_orders: set[str] | None = None,
    verified_unpaid_orders: set[str] | None = None,
    user_phones: set[str] | None = None,
    user_amounts: set[int] | None = None,
    verified_amounts: set[int] | None = None,
) -> list[Violation]:
    catalog_records = [*records, *(session_records or [])]
    results = (
        check_amounts_grounded(
            reply,
            catalog_records,
            user_amounts=user_amounts,
            verified_amounts=verified_amounts,
        ),
        check_sku_grounded(reply, catalog_records),
        check_phone_grounded(reply, catalog_records, user_phones=user_phones),
        check_action_claims(
            reply,
            records,
            user_codes=user_codes,
            session_records=session_records,
            verified_paid_orders=verified_paid_orders,
            verified_unpaid_orders=verified_unpaid_orders,
        ),
        check_receipt_replay(reply, records),
    )
    return [violation for violation in results if violation is not None]
