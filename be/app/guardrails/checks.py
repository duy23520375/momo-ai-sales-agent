import re
from dataclasses import dataclass
from typing import Any

AMOUNT_RE = re.compile(
    r"(?<!\d)(\d{1,3}(?:[.,]\d{3})+|\d{4,})\s*(?:đ|₫|vnđ|vnd)(?![A-Za-zÀ-ỹ0-9_])",
    re.IGNORECASE,
)
SKU_RE = re.compile(r"\b[A-Z]{2,4}-\d{3}\b")
CODE_RE = re.compile(r"\b(?:DH|BH|AP)-\d{4,}\b")

ORDER_CLAIM_RE = re.compile(r"đã\s+(?:tạo|lên|chốt)\s+đơn", re.IGNORECASE)
TICKET_CLAIM_RE = re.compile(r"đã\s+(?:tạo|mở|ghi\s+nhận)\s+phiếu", re.IGNORECASE)
PAYMENT_CLAIM_RE = re.compile(
    r"(?:đã\s+nhận\s+được|đã\s+xác\s+nhận)\s+thanh\s+toán|thanh\s+toán\s+thành\s+công"
    # Paraphrases: "đã nhận được tiền", "đã nhận đủ 2.000đ", "tiền đã về". A bare number only
    # counts with a currency unit ("đã nhận được 2 yêu cầu/đơn" is not a payment claim).
    r"|đã\s+nhận\s+(?:được\s+|đủ\s+)+(?:tiền|chuyển\s+khoản|khoản|thanh\s+toán"
    r"|\d[\d.,]*\s*(?:đ|₫|vnđ|vnd|k|nghìn|ngàn|triệu)(?![A-Za-zÀ-ỹ0-9_]))"
    r"|tiền\s+đã\s+về",
    re.IGNORECASE,
)
# Negated / conditional wording right before a claim ("chưa thấy tiền đã về",
# "Khi tiền đã về", "Nếu shop đã nhận được tiền") describes a state, not a confirmation.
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
    {"url", "vietqr_url", "image_url", "bank_id", "account_no", "account_name"}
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


def check_amounts_grounded(reply: str, records: list[ToolRecord]) -> Violation | None:
    allowed_ints, joined_strings = _extract_ground_truth(records)
    for m in AMOUNT_RE.finditer(reply):
        raw_num = m.group(1)
        normalized = int(raw_num.replace(".", "").replace(",", ""))
        whole_num_in_text = bool(
            re.search(rf"(?<!\d){re.escape(raw_num)}(?!\d)", joined_strings)
        )
        if normalized not in allowed_ints and not whole_num_in_text:
            return Violation(
                code="ungrounded_amount",
                hint=(
                    f"Số tiền '{m.group(0)}' chưa có trong kết quả tool của lượt này. "
                    "Hãy gọi search_products hoặc calculate_quote để lấy giá và tổng tiền thật."
                ),
            )
    return None


def check_sku_grounded(reply: str, records: list[ToolRecord]) -> Violation | None:
    _, joined_strings = _extract_ground_truth(records)
    known_skus = set(SKU_RE.findall(joined_strings))
    for sku in SKU_RE.findall(reply):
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
        set(CODE_RE.findall(joined_strings))
        | set(CODE_RE.findall(prior_joined))
        | (user_codes or set())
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

    if TICKET_CLAIM_RE.search(reply) and not any(
        r.name == "upsert_support_ticket" for r in ok_records
    ):
        return Violation(
            code="fabricated_action",
            hint=(
                "Không được nói đã tạo/mở/ghi nhận phiếu khi upsert_support_ticket "
                "chưa chạy thành công trong lượt này."
            ),
        )

    if _has_payment_claim(reply):
        paid_codes: set[str] = set(verified_paid_orders or set())
        current_receipt_valid = False
        for r in ok_records:
            if r.name == "verify_payment_receipt" and r.output.get("risk_status") == "valid":
                current_receipt_valid = True
                if r.output.get("order_code"):
                    paid_codes.add(str(r.output["order_code"]))
            elif (
                r.name == "verify_and_lookup_order"
                and isinstance(r.output.get("order"), dict)
                and r.output["order"].get("payment_status") == "paid"
                and r.output.get("order_code")
            ):
                paid_codes.add(str(r.output["order_code"]))

        mentioned_dh = {c for c in CODE_RE.findall(reply) if c.startswith("DH-")}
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

    for code in CODE_RE.findall(reply):
        if code not in known_codes:
            return Violation(
                code="fabricated_action",
                hint=(
                    f"Mã '{code}' không có trong kết quả tool của lượt này. "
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


def run_guardrails(
    reply: str,
    records: list[ToolRecord],
    user_codes: set[str] | None = None,
    session_records: list[ToolRecord] | None = None,
    verified_paid_orders: set[str] | None = None,
    verified_unpaid_orders: set[str] | None = None,
) -> list[Violation]:
    # SKU and amounts can reference verified tool results from earlier turns in the same session,
    # whereas action claims (order/ticket/payment confirmation) MUST stay strictly current-turn.
    catalog_records = [*records, *(session_records or [])]
    results = (
        check_amounts_grounded(reply, catalog_records),
        check_sku_grounded(reply, catalog_records),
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
