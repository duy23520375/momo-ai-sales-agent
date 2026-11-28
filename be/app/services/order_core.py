import logging
import re
import unicodedata
from collections.abc import Iterable
from typing import Any
from uuid import uuid4

from sqlalchemy import and_, case, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Customer, KBEdge, Order, Product
from app.services.approval_core import find_draft_discount
from app.services.customer_core import DEFAULT_CUSTOMER_NAME, normalize_vn_phone
from app.services.pricing_core import (
    INSTALLMENT_MIN_TOTAL,
    VALID_INSTALLMENT_MONTHS,
    ProductLike,
    compute_quote,
)
from app.services.vietqr import build_vietqr_url

logger = logging.getLogger(__name__)

REPLACEMENT_EDGE_RELS: tuple[str, ...] = ("REPLACES", "RELATED")
CROSS_SELL_EDGE_RELS: tuple[str, ...] = ("ACCESSORY_OF", "COMPATIBLE_WITH")

CONFIRMATION_REQUIRED_RESULT: dict[str, Any] = {
    "ok": False,
    "error": "CONFIRMATION_REQUIRED",
    "message": (
        "Cần xác nhận từ khách hàng ở một lượt riêng trước khi chốt đơn. "
        "Hãy gọi calculate_quote cho đúng sản phẩm, số lượng (và kỳ hạn trả góp nếu có), "
        "sau đó tóm tắt đầy đủ sản phẩm, số lượng, tổng tiền, họ tên, số điện thoại, địa chỉ "
        "và phương thức thanh toán để khách xác nhận ở lượt kế tiếp rồi mới gọi lại với "
        "confirmed_by_user=True."
    ),
}

ACCOUNT_ORDER_PROTECTED_RESULT: dict[str, Any] = {
    "ok": False,
    "error": "ACCOUNT_PROTECTED",
    "message": (
        "Số điện thoại này thuộc tài khoản TechDesk đã đặt mật khẩu. "
        "Anh/chị vui lòng đăng nhập đúng tài khoản đó (hoặc dùng số điện thoại nhận hàng khác) "
        "trước khi chốt đơn để bảo mật lịch sử đơn hàng nhé."
    ),
}

QUOTE_CHANGED_RESULT: dict[str, Any] = {
    "ok": False,
    "error": "QUOTE_CHANGED",
    "message": (
        "Giá hoặc chiết khấu của đơn đã thay đổi. Hãy báo giá lại, tóm tắt số tiền mới "
        "và chờ khách xác nhận ở lượt tiếp theo trước khi tạo đơn."
    ),
}

PAYMENT_METHOD_ALIASES: dict[str, str] = {
    "vietqr": "vietqr",
    "qr": "vietqr",
    "bank_transfer": "vietqr",
    "chuyen_khoan": "vietqr",
    "installment": "installment",
    "tra_gop": "installment",
    "cod": "cod",
}

_ERROR_PRIORITY: dict[str, int] = {
    "UNKNOWN_SKU": 1,
    "OUT_OF_STOCK": 2,
    "INSUFFICIENT_STOCK": 3,
    "INSTALLMENT_NOT_ELIGIBLE": 4,
    "INVALID_ORDER": 5,
}


class _OrderRollback(Exception):
    """Internal control-flow exception to guarantee clean transaction rollback."""

    def __init__(self, payload: dict[str, Any], problem_skus: list[str] | None = None) -> None:
        super().__init__(payload.get("error", "ORDER_ROLLBACK"))
        self.payload = payload
        self.problem_skus = problem_skus or []


def normalize_payment_method(payment_method: str) -> str | None:
    key = payment_method.strip().lower().replace(" ", "_")
    return PAYMENT_METHOD_ALIASES.get(key)


def aggregate_order_items(items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate duplicate SKUs while preserving first-seen order."""
    totals: dict[str, int] = {}
    order: list[str] = []
    for raw in items:
        sku = str(raw.get("sku", "")).strip().upper()
        raw_qty = raw.get("qty", 0)
        if isinstance(raw_qty, bool) or not isinstance(raw_qty, int):
            raise ValueError(f"INVALID_ITEM:{sku}")
        if not sku or raw_qty <= 0:
            raise ValueError(f"INVALID_ITEM:{sku}")
        if sku not in totals:
            order.append(sku)
            totals[sku] = raw_qty
        else:
            totals[sku] += raw_qty
    return [{"sku": sku, "qty": totals[sku]} for sku in order]


def format_order_code(order_id: int) -> str:
    return f"DH-{int(order_id):04d}"


_CONFIRM_EMOJIS = ("👍", "👌", "✅")
_DISALLOWED_CHAR_RE = re.compile(r"[^\w\s,.\n!;:/'’\-]", re.UNICODE)

# Accented Vietnamese grammar (used whenever message contains any Vietnamese diacritic).
# Preserves exact tone marks so 'dừng' != 'đúng', 'à'/'á' != 'ạ', 'đã' != 'dạ',
# 'ủa' != 'ừa', 'bàn' != 'bạn', 'đỏ' != 'đó', 'vàng' != 'vâng'.
_VN_PREFIX = (
    r"(?:(?:dạ|vâng|à\s+vâng|ừ|ừa|ờ|ok|oke|okê|okay|oki|okie|okela|okk|sure|"
    r"mình|anh|chị|em|tôi|bên\s+mình)\s+){0,2}"
)
_VN_SUFFIX = (
    r"(?:\s+(?:đơn(?:\s+hàng)?|hàng|luôn|ngay|đi|nhé|nha|ạ|ơi|em|e|anh|chị|shop|bạn|"
    r"giúp|hộ|cho|mình|tôi|rồi|r|đó|này|nhanh|please|now)){0,5}"
)
_VN_STRONG_CLAUSE_RE = re.compile(
    r"^(?:thôi\s+)?"
    + _VN_PREFIX
    + r"(?:"
    r"chốt(?:\s+đơn(?:\s+hàng)?)?"
    r"|xác\s+nhận(?:\s+(?:đặt\s+đơn|chốt\s+đơn|đặt\s+hàng|đơn(?:\s+hàng)?))?"
    r"|đồng\s+ý(?:\s+(?:đặt\s+đơn|chốt\s+đơn|đặt\s+hàng|mua))?"
    r"|đặt(?:\s+(?:đơn(?:\s+hàng)?|hàng|luôn|đi|ngay|giúp|hộ|cho))"
    r"|lên\s+đơn(?:\s+hàng)?"
    r"|tạo\s+đơn(?:\s+hàng)?"
    r"|làm\s+đơn(?:\s+hàng)?"
    r"|mua(?:\s+(?:luôn|ngay|đi))?"
    r"|lấy(?:\s+(?:luôn|ngay|đi))"
    r"|(?:gửi|xuất)\s+(?:mã\s+)?(?:qr|vietqr)"
    r"|tiến\s+hành"
    r"|triển"
    r"|confirm(?:ed)?"
    r"|go\s+ahead"
    r"|proceed"
    r")"
    + _VN_SUFFIX
    + r"$"
)
_VN_AFFIRMATIVE_CLAUSE_RE = re.compile(
    r"^(?:"
    r"(?:(?:dạ|vâng|ừ|ừa|ok|oke|okê|okay|oki|okie|okela|okk)\s+)?"
    r"(?:dạ|vâng|ừ|ừa|uk|uh|uhm|ok(?:\s+(?:ok|rồi|r))?|oke|okê|okay|oki|okie|okela|okk|sure|"
    r"yes|yep|yeah|đúng(?:\s+(?:rồi|r))?|chuẩn(?:\s+(?:rồi|r))?|"
    r"được(?:\s+(?:rồi|r))?|đc(?:\s+(?:rồi|r))?|duyệt(?:\s+luôn)?)"
    r"(?:\s+(?:em|e|anh|chị|shop|bạn|nhé|nha|ạ|ơi|đi|luôn|nhanh|rồi|r|đó|please)){0,3}"
    r")$"
)
_VN_SECONDARY_CLAUSE_RE = re.compile(
    r"^(?:(?:mình|anh|chị|em|tôi)\s+)?"
    r"(?:chuyển\s+khoản|quét\s+(?:mã\s+)?qr|vietqr|"
    r"cảm\s+ơn(?:\s+(?:em|shop|anh|chị|bạn|nhiều|ạ|nhé|nha)){0,2}|"
    r"thanks?(?:\s+you)?|tks)"
    r"(?:\s+(?:nhé|nha|ạ|em|shop)){0,2}$"
)

# Unaccented ASCII-only grammar (used ONLY when entire message has zero diacritics).
# Intentionally excludes ambiguous folded tokens: dung, ua, da, do, ban, vang, a, thoi.
_ASCII_PREFIX = (
    r"(?:(?:ok|oke|okay|oki|okie|okela|okk|sure|minh|anh|chi|em|toi|ben\s+minh)\s+){0,2}"
)
_ASCII_SUFFIX = (
    r"(?:\s+(?:don(?:\s+hang)?|hang|luon|ngay|di|nhe|nha|oi|em|e|anh|chi|shop|"
    r"giup|ho|cho|minh|toi|roi|nay|nhanh|please|now)){0,5}"
)
_ASCII_STRONG_CLAUSE_RE = re.compile(
    r"^"
    + _ASCII_PREFIX
    + r"(?:"
    r"chot(?:\s+don(?:\s+hang)?)?"
    r"|xac\s+nhan(?:\s+(?:dat\s+don|chot\s+don|dat\s+hang|don(?:\s+hang)?))?"
    r"|dong\s+y(?:\s+(?:dat\s+don|chot\s+don|dat\s+hang|mua))?"
    r"|dat(?:\s+(?:don(?:\s+hang)?|hang|luon|di|ngay|giup|ho|cho))"
    r"|len\s+don(?:\s+hang)?"
    r"|tao\s+don(?:\s+hang)?"
    r"|lam\s+don(?:\s+hang)?"
    r"|mua(?:\s+(?:luon|ngay|di))?"
    r"|lay(?:\s+(?:luon|ngay|di))"
    r"|(?:gui|xuat)\s+(?:ma\s+)?(?:qr|vietqr)"
    r"|tien\s+hanh"
    r"|trien"
    r"|confirm(?:ed)?"
    r"|go\s+ahead"
    r"|proceed"
    r")"
    + _ASCII_SUFFIX
    + r"$"
)
_ASCII_AFFIRMATIVE_CLAUSE_RE = re.compile(
    r"^(?:"
    r"(?:(?:ok|oke|okay|oki|okie|okela|okk)\s+)?"
    r"(?:uk|uh|uhm|ok(?:\s+(?:ok|roi|r))?|oke|okay|oki|okie|okela|okk|sure|"
    r"yes|yep|yeah|dung\s+(?:roi|r)|chuan(?:\s+(?:roi|r))?|"
    r"duoc(?:\s+(?:roi|r))?|dc(?:\s+(?:roi|r))?|duyet(?:\s+luon)?)"
    r"(?:\s+(?:em|e|anh|chi|shop|nhe|nha|oi|di|luon|nhanh|roi|r|please)){0,3}"
    r")$"
)
_ASCII_SECONDARY_CLAUSE_RE = re.compile(
    r"^(?:(?:minh|anh|chi|em|toi)\s+)?"
    r"(?:chuyen\s+khoan|quet\s+(?:ma\s+)?qr|vietqr|"
    r"cam\s+on(?:\s+(?:em|shop|anh|chi|nhieu|nhe|nha)){0,2}|"
    r"thanks?(?:\s+you)?|tks)"
    r"(?:\s+(?:nhe|nha|em|shop)){0,2}$"
)


def is_explicit_user_confirmation(text: str) -> bool:
    """Strict whole-message whitelist verifying the customer unambiguously confirmed the order.

    Normalizes NFKC (handles NFD Vietnamese & full-width ASCII) and matches accented
    Vietnamese directly without stripping diacritics so tone collisions ('dừng' vs 'đúng',
    'à'/'á' vs 'ạ', 'đã' vs 'dạ', 'ủa' vs 'ừa', 'bàn' vs 'bạn', 'đỏ' vs 'đó', 'vàng' vs 'vâng')
    cannot slip through. Rejects non-confirmation emojis (e.g. '😡👍', '❌👍').
    """
    raw = unicodedata.normalize("NFKC", (text or "").strip())
    if not raw or "?" in raw or "？" in raw:
        return False

    has_confirm_emoji = any(emoji in raw for emoji in _CONFIRM_EMOJIS)
    stripped_emoji = raw
    for emoji in _CONFIRM_EMOJIS:
        stripped_emoji = stripped_emoji.replace(emoji, " ")

    # Reject any non-confirm emoji or unexpected symbol (e.g. 😡, 🤔, ❌, 👎).
    if _DISALLOWED_CHAR_RE.search(stripped_emoji):
        return False

    lowered = stripped_emoji.lower()
    # Collapse 3+ repeated consecutive letters (e.g. 'chốtttt' -> 'chốt', 'okkkk' -> 'ok').
    normalized = re.sub(r"([a-zà-ỹđ])\1{2,}", r"\1", lowered)
    has_diacritics = any(ord(ch) > 127 for ch in normalized)

    raw_clauses = re.split(r"[,.\n!;:/\-]+", normalized)
    clauses = [" ".join(re.sub(r"['’]", " ", c).split()) for c in raw_clauses]
    clauses = [c for c in clauses if c]

    if not clauses:
        return has_confirm_emoji
    if len(clauses) > 3:
        return False

    strong_re = _VN_STRONG_CLAUSE_RE if has_diacritics else _ASCII_STRONG_CLAUSE_RE
    affirm_re = _VN_AFFIRMATIVE_CLAUSE_RE if has_diacritics else _ASCII_AFFIRMATIVE_CLAUSE_RE
    secondary_re = _VN_SECONDARY_CLAUSE_RE if has_diacritics else _ASCII_SECONDARY_CLAUSE_RE

    has_strong = False
    has_affirmative = False
    has_secondary = False
    for clause in clauses:
        if strong_re.match(clause):
            has_strong = True
            continue
        if affirm_re.match(clause):
            has_affirmative = True
            continue
        if secondary_re.match(clause):
            has_secondary = True
            continue
        return False

    # Secondary clauses (e.g. "cảm ơn shop", "mình chuyển khoản") require a strong
    # confirmation verb (so "Ok cảm ơn shop" stays False while "Chốt, mình chuyển khoản" passes).
    if has_secondary and not has_strong:
        return False

    return has_strong or has_affirmative or has_confirm_emoji


async def _find_related_products(
    session: AsyncSession,
    source_skus: list[str],
    exclude_skus: set[str],
    allowed_rels: tuple[str, ...] | None = None,
    fallback_categories: list[str] | None = None,
    source_categories_by_sku: dict[str, str] | None = None,
    require_same_category_for_related: bool = False,
    only_in_stock: bool = True,
    limit: int = 3,
) -> list[dict[str, Any]]:
    related: list[dict[str, Any]] = []
    seen: set[str] = set(exclude_skus)
    allowed_cat_set = set(fallback_categories or [])
    src_cat_map = source_categories_by_sku or {}

    if source_skus:
        edge_stmt = select(KBEdge).where(
            KBEdge.src_type == "product",
            KBEdge.src_id.in_(source_skus),
            KBEdge.dst_type == "product",
        )
        if allowed_rels:
            edge_stmt = edge_stmt.where(KBEdge.rel.in_(allowed_rels))
        edges = list((await session.execute(edge_stmt)).scalars().all())
        if allowed_rels:
            rel_rank = {rel: idx for idx, rel in enumerate(allowed_rels)}
            edges.sort(key=lambda e: (rel_rank.get(e.rel, 99), e.dst_id, e.src_id))
        candidate_edges = [edge for edge in edges if edge.dst_id not in seen]
        dst_skus = list(dict.fromkeys(e.dst_id for e in candidate_edges))
        if dst_skus:
            prod_stmt = select(Product).where(Product.sku.in_(dst_skus))
            if only_in_stock:
                prod_stmt = prod_stmt.where(Product.stock > 0)
            prods_by_sku = {
                prod.sku: prod for prod in (await session.execute(prod_stmt)).scalars().all()
            }
            for edge in candidate_edges:
                prod = prods_by_sku.get(edge.dst_id)
                if prod is None or prod.sku in seen:
                    continue
                if require_same_category_for_related and edge.rel == "RELATED":
                    expected_cat = src_cat_map.get(edge.src_id)
                    if expected_cat is not None:
                        if prod.category != expected_cat:
                            continue
                    elif allowed_cat_set and prod.category not in allowed_cat_set:
                        continue
                seen.add(prod.sku)
                related.append(
                    {
                        "sku": prod.sku,
                        "name": prod.name,
                        "price": prod.price,
                        "stock": prod.stock,
                    }
                )
                if len(related) >= limit:
                    break

    if len(related) < limit and fallback_categories:
        cat_stmt = select(Product).where(
            Product.category.in_(fallback_categories),
            Product.sku.notin_(seen),
        )
        if only_in_stock:
            cat_stmt = cat_stmt.where(Product.stock > 0)
        cat_stmt = cat_stmt.order_by(Product.sku).limit(limit - len(related))
        for prod in (await session.execute(cat_stmt)).scalars().all():
            if prod.sku not in seen:
                seen.add(prod.sku)
                related.append(
                    {
                        "sku": prod.sku,
                        "name": prod.name,
                        "price": prod.price,
                        "stock": prod.stock,
                    }
                )

    return related


def _build_quote_error(
    warnings: list[str],
    products_by_sku: dict[str, Product],
) -> tuple[str, str, list[str]]:
    problem_skus: list[str] = []
    details: list[str] = []
    error_codes: list[str] = []

    for w in warnings:
        parts = w.split(":")
        tag = parts[0]
        sku = parts[1] if len(parts) > 1 else ""
        if tag == "UNKNOWN_SKU":
            error_codes.append("UNKNOWN_SKU")
            details.append(f"Mã sản phẩm {sku} không tồn tại trong hệ thống")
        elif tag == "OUT_OF_STOCK":
            error_codes.append("OUT_OF_STOCK")
            problem_skus.append(sku)
            prod = products_by_sku.get(sku)
            label = f"{prod.name} ({sku})" if prod else sku
            details.append(f"{label} hiện đã hết hàng")
        elif tag == "INSUFFICIENT_STOCK":
            error_codes.append("INSUFFICIENT_STOCK")
            problem_skus.append(sku)
            prod = products_by_sku.get(sku)
            label = f"{prod.name} ({sku})" if prod else sku
            avail = prod.stock if prod else 0
            details.append(f"{label} chỉ còn {avail} sản phẩm trong kho")
        elif tag == "INSTALLMENT_NOT_ELIGIBLE":
            error_codes.append("INSTALLMENT_NOT_ELIGIBLE")
            details.append(
                f"Trả góp 0% chỉ áp dụng cho đơn từ {INSTALLMENT_MIN_TOTAL:,}đ ".replace(",", ".")
                + "với kỳ hạn 3 hoặc 6 tháng"
            )
        else:
            error_codes.append("INVALID_ORDER")
            details.append(w)

    error_code = (
        min(error_codes, key=lambda code: _ERROR_PRIORITY.get(code, 99))
        if error_codes
        else "INVALID_ORDER"
    )
    message = "; ".join(details) + "." if details else "Không thể tạo đơn hàng do lỗi dữ liệu."
    return error_code, message, problem_skus


async def create_order_in_session(
    session: AsyncSession,
    *,
    name: str,
    phone: str,
    address: str,
    items: list[dict[str, Any]],
    payment_method: str,
    installment_months: int | None,
    confirmed_by_user: bool,
    authenticated_customer_id: int | None = None,
    chat_session_id: str | None = None,
    confirmed_quote_total: int | None = None,
    confirmed_quote_approval_code: str | None = None,
) -> dict[str, Any]:
    if not confirmed_by_user:
        return dict(CONFIRMATION_REQUIRED_RESULT)

    clean_name = name.strip()
    raw_phone = phone.strip()
    clean_address = address.strip()
    if not clean_name or not raw_phone or not clean_address:
        return {
            "ok": False,
            "error": "MISSING_CUSTOMER_INFO",
            "message": "Thiếu thông tin họ tên, số điện thoại hoặc địa chỉ giao hàng.",
        }

    clean_phone = normalize_vn_phone(raw_phone)
    if clean_phone is None:
        return {
            "ok": False,
            "error": "INVALID_PHONE",
            "message": "Số điện thoại chưa đúng định dạng 10 số Việt Nam (vd 0901234567).",
        }

    method = normalize_payment_method(payment_method)
    if method is None:
        return {
            "ok": False,
            "error": "INVALID_PAYMENT_METHOD",
            "message": "Phương thức thanh toán chưa hỗ trợ (chọn vietqr, installment hoặc cod).",
        }

    effective_installment_months = installment_months if method == "installment" else None
    if method == "installment" and effective_installment_months not in VALID_INSTALLMENT_MONTHS:
        return {
            "ok": False,
            "error": "INSTALLMENT_NOT_ELIGIBLE",
            "message": "Thanh toán trả góp 0% cần chọn kỳ hạn 3 hoặc 6 tháng.",
        }

    try:
        normalized_items = aggregate_order_items(items)
    except ValueError:
        return {
            "ok": False,
            "error": "INVALID_ITEMS",
            "message": "Danh sách sản phẩm chưa hợp lệ (cần mã SKU và số lượng nguyên dương).",
        }

    if not normalized_items:
        return {
            "ok": False,
            "error": "INVALID_ITEMS",
            "message": "Đơn hàng phải có ít nhất 1 sản phẩm.",
        }

    sorted_skus = sorted(item["sku"] for item in normalized_items)
    requested_sku_set = set(sorted_skus)
    fallback_categories: list[str] = []
    source_categories_by_sku: dict[str, str] = {}

    try:
        async with session.begin():
            # Serialize checkout with the owner's decision for this draft.
            draft_ticket = (
                await find_draft_discount(session, chat_session_id, normalized_items, lock=True)
                if chat_session_id
                else None
            )
            approval = (
                draft_ticket
                if draft_ticket is not None and draft_ticket.status == "approved"
                else None
            )
            approval_code = approval.code if approval is not None else None
            if approval_code != confirmed_quote_approval_code or (
                approval is not None and confirmed_quote_total is None
            ):
                return dict(QUOTE_CHANGED_RESULT)

            # Lock product rows in deterministic SKU order to prevent deadlocks.
            prod_stmt = (
                select(Product)
                .where(Product.sku.in_(sorted_skus))
                .order_by(Product.sku)
                .with_for_update()
            )
            locked_products = list((await session.execute(prod_stmt)).scalars().all())
            products_by_sku = {p.sku: p for p in locked_products}

            products_map = {
                p.sku: ProductLike(
                    sku=p.sku,
                    name=p.name,
                    price=p.price,
                    stock=p.stock,
                    wholesale_min_qty=p.wholesale_min_qty,
                    wholesale_discount_pct=p.wholesale_discount_pct,
                )
                for p in locked_products
            }

            quote = compute_quote(
                products_map,
                normalized_items,
                installment_months=effective_installment_months,
                approved_discount_pct=(
                    approval.payload["approved_discount_pct"] if approval is not None else None
                ),
            )

            if quote["warnings"] or not quote["lines"]:
                error_code, message, problem_skus = _build_quote_error(
                    quote["warnings"], products_by_sku
                )
                source_categories_by_sku = {
                    sku: products_by_sku[sku].category
                    for sku in problem_skus
                    if sku in products_by_sku
                }
                fallback_categories = sorted(set(source_categories_by_sku.values()))
                raise _OrderRollback(
                    payload={
                        "ok": False,
                        "error": error_code,
                        "message": message,
                        "warnings": quote["warnings"],
                    },
                    problem_skus=problem_skus,
                )

            if confirmed_quote_total is not None and quote["total"] != confirmed_quote_total:
                return dict(QUOTE_CHANGED_RESULT)

            # Atomic stock deduction on locked rows.
            remaining_stock: dict[str, int] = {}
            for line in quote["lines"]:
                sku = line["sku"]
                products_by_sku[sku].stock -= int(line["qty"])
                remaining_stock[sku] = int(products_by_sku[sku].stock)

            # Atomic PostgreSQL upsert for Customer (prevents UniqueViolationError under race).
            # Sets customer_type="b2b" on wholesale orders and replaces default "Khách hàng" name.
            target_customer_type = "b2b" if quote["discount"] > 0 else "retail"
            insert_stmt = pg_insert(Customer).values(
                name=clean_name,
                phone=clean_phone,
                customer_type=target_customer_type,
                profile={},
            )
            update_set: dict[str, Any] = {
                "name": case(
                    (
                        and_(
                            Customer.name == DEFAULT_CUSTOMER_NAME,
                            Customer.password_hash.is_(None),
                        ),
                        insert_stmt.excluded.name,
                    ),
                    else_=Customer.name,
                )
            }
            if target_customer_type == "b2b":
                update_set["customer_type"] = case(
                    (Customer.password_hash.is_(None), "b2b"),
                    else_=Customer.customer_type,
                )
            can_link_customer = (
                Customer.password_hash.is_(None)
                if authenticated_customer_id is None
                else or_(
                    Customer.password_hash.is_(None),
                    Customer.id == authenticated_customer_id,
                )
            )
            cust_upsert_stmt = insert_stmt.on_conflict_do_update(
                index_elements=[Customer.phone],
                set_=update_set,
                where=can_link_customer,
            ).returning(Customer.id, Customer.name)
            cust_row = (await session.execute(cust_upsert_stmt)).first()
            if cust_row is None:
                raise _OrderRollback(payload=dict(ACCOUNT_ORDER_PROTECTED_RESULT))
            customer_id = int(cust_row[0])
            stored_customer_name = str(cust_row[1])

            # Atomic DH-xxxx generation from Postgres Order.id sequence (same pattern as BH/AP).
            order = Order(
                order_code=f"PENDING-{uuid4().hex[:16]}",
                customer_id=customer_id,
                items=quote["lines"],
                subtotal=quote["subtotal"],
                discount=quote["discount"],
                total=quote["total"],
                payment_method=method,
                installment_months=effective_installment_months if quote["installment"] else None,
                payment_status="pending",
                order_status="created",
                shipping_address=clean_address,
            )
            session.add(order)
            await session.flush()
            order.order_code = format_order_code(order.id)
            if draft_ticket is not None:
                draft_ticket.order_code = order.order_code
            await session.flush()
            order_code = order.order_code

    except _OrderRollback as abort:
        related_alternatives = await _find_related_products(
            session,
            source_skus=abort.problem_skus,
            exclude_skus=requested_sku_set,
            allowed_rels=REPLACEMENT_EDGE_RELS,
            fallback_categories=fallback_categories,
            source_categories_by_sku=source_categories_by_sku,
            require_same_category_for_related=True,
            only_in_stock=True,
            limit=3,
        )
        payload = dict(abort.payload)
        if related_alternatives:
            payload["related"] = related_alternatives
        return payload

    # Fetch 1-hop cross-sell accessories after commit (locks already released).
    try:
        related_accessories = await _find_related_products(
            session,
            source_skus=sorted_skus,
            exclude_skus=requested_sku_set,
            allowed_rels=CROSS_SELL_EDGE_RELS,
            only_in_stock=True,
            limit=2,
        )
    except Exception:
        logger.warning("Cross-sell lookup failed for order %s", order_code, exc_info=True)
        related_accessories = []

    vietqr_url: str | None = None
    artifact: dict[str, Any] | None = None
    if method != "cod":
        vietqr_url = build_vietqr_url(
            amount=quote["total"],
            add_info=order_code,
            bank_id=settings.shop_bank_id,
            account_no=settings.shop_account_no,
            account_name=settings.shop_account_name,
        )
        artifact = {
            "type": "qr",
            "order_code": order_code,
            "amount": quote["total"],
            "url": vietqr_url,
            "bank_id": settings.shop_bank_id,
            "account_no": settings.shop_account_no,
            "account_name": settings.shop_account_name,
            "add_info": order_code,
        }

    result: dict[str, Any] = {
        "ok": True,
        "order_code": order_code,
        "customer_name": stored_customer_name,
        "phone": clean_phone,
        "shipping_address": clean_address,
        "items": quote["lines"],
        "subtotal": quote["subtotal"],
        "discount": quote["discount"],
        "total": quote["total"],
        "amount": quote["total"],
        "payment_method": method,
        "installment": quote["installment"],
        "payment_status": "pending",
        "order_status": "created",
        "remaining_stock": remaining_stock,
        "vietqr_url": vietqr_url,
        "related": related_accessories,
    }
    if artifact is not None:
        result["artifact"] = artifact
    if approval_code is not None:
        result["approval_code"] = approval_code
    return result
