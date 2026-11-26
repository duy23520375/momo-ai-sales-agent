import re
import unicodedata
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import func, literal_column, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.models import Order, PaymentReceipt, Ticket
from app.services.approval_core import AWAITING_APPROVAL_STATUSES, format_approval_code
from app.services.order_core import format_order_code

# Matches DH-0012, DH-12, DH 0012, DH_0012, DH0012 while avoiding "DH 2 cái".
_TRANSFER_ORDER_CODE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:DH|dh|Dh|dH)(?:-\s*0*(\d{1,8})|[\s_]+0*(\d{3,8})|0*(\d{3,8}))(?!\d)"
)


def extract_order_code_from_transfer(
    content: str | None,
    code_hint: str | None = None,
) -> str | None:
    """Trích xuất và chuẩn hóa mã đơn DH-xxxx từ nội dung chuyển khoản ngân hàng."""
    for candidate in (code_hint, content):
        if not candidate or not str(candidate).strip():
            continue
        normalized = unicodedata.normalize("NFKC", str(candidate))
        for match in _TRANSFER_ORDER_CODE_RE.finditer(normalized):
            digits = match.group(1) or match.group(2) or match.group(3)
            if digits:
                order_num = int(digits)
                if order_num > 0:
                    return format_order_code(order_num)
    return None


async def _upsert_payment_approval_ticket_row(
    session: AsyncSession,
    *,
    locked_tickets: list[Ticket],
    order_code: str,
    approval_kind: str,
    summary: str,
    excess_transfer: bool = False,
    extra_payload: dict[str, Any] | None = None,
) -> tuple[Ticket, str]:
    new_comment = {
        "text": summary,
        "created_at": datetime.now(UTC).isoformat(),
    }
    existing = next(
        (
            t
            for t in reversed(locked_tickets)
            if (t.payload or {}).get("approval_kind") == approval_kind
            and bool((t.payload or {}).get("excess_transfer", False)) is excess_transfer
        ),
        None,
    )

    if existing is not None:
        existing.comments = [*list(existing.comments or []), new_comment]
        existing.priority = "high"
        if extra_payload:
            merged_payload = {**dict(existing.payload or {}), **extra_payload}
            existing.payload = merged_payload
        await session.flush()
        return existing, "updated"

    payload: dict[str, Any] = {
        "approval_kind": approval_kind,
        "requested_discount_pct": None,
    }
    if excess_transfer:
        payload["excess_transfer"] = True
    if extra_payload:
        payload.update(extra_payload)

    ticket = Ticket(
        code=f"PENDING-{uuid4().hex[:16]}",
        kind="approval",
        order_code=order_code,
        status="pending",
        priority="high",
        summary=summary,
        payload=payload,
        comments=[new_comment],
    )
    session.add(ticket)
    await session.flush()
    ticket.code = format_approval_code(ticket.id)
    await session.flush()
    return ticket, "created"


async def _upsert_payment_approval_ticket(
    session: AsyncSession,
    *,
    locked_tickets: list[Ticket],
    order_code: str,
    approval_kind: str,
    summary: str,
    excess_transfer: bool = False,
    extra_payload: dict[str, Any] | None = None,
) -> str:
    ticket, _ = await _upsert_payment_approval_ticket_row(
        session,
        locked_tickets=locked_tickets,
        order_code=order_code,
        approval_kind=approval_kind,
        summary=summary,
        excess_transfer=excess_transfer,
        extra_payload=extra_payload,
    )
    return str(ticket.code)


UNMATCHED_TRANSFER_KEY = "unmatched_transfer"
_UNMATCHED_CONTENT_MAX = 160
_CANDIDATE_SCAN_LIMIT = 50
_CANDIDATE_ORDER_LIMIT = 5
_CANDIDATE_ORDER_WINDOW_SQL = "interval '48 hours'"


def _fmt_vnd(amount: int) -> str:
    return f"{int(amount):,}₫".replace(",", ".")


def is_open_customer_claim(ticket: Ticket) -> bool:
    payload = ticket.payload or {}
    return (
        payload.get("approval_kind") == "receipt_review"
        and not payload.get("excess_transfer")
        and not payload.get(UNMATCHED_TRANSFER_KEY)
    )


async def _suggest_orders_for_unmatched(
    session: AsyncSession,
    *,
    amount: int,
) -> tuple[list[dict[str, Any]], list[Ticket]]:
    """Gợi ý (không tự gán) các đơn chuyển khoản đang chờ có ĐÚNG số tiền này, tạo trong
    `_CANDIDATE_ORDER_WINDOW_SQL`, mới nhất trước; kèm phiếu "khách báo đã chuyển" của các đơn
    đó (khóa FOR UPDATE để ghi thêm ứng viên mà không mất cập nhật song song)."""
    orders = (
        await session.execute(
            select(Order)
            .where(
                Order.total == int(amount),
                Order.payment_status == "pending",
                Order.order_status == "created",
                Order.payment_method != "cod",
                Order.created_at >= func.now() - literal_column(_CANDIDATE_ORDER_WINDOW_SQL),
            )
            .order_by(Order.created_at.desc())
            .limit(_CANDIDATE_ORDER_LIMIT)
        )
    ).scalars().all()
    if not orders:
        return [], []

    claims = [
        t
        for t in (
            await session.execute(
                select(Ticket)
                .where(
                    Ticket.kind == "approval",
                    Ticket.status.in_(AWAITING_APPROVAL_STATUSES),
                    Ticket.order_code.in_([o.order_code for o in orders]),
                )
                .order_by(Ticket.id.asc())
                .with_for_update()
            )
        )
        .scalars()
        .all()
        if is_open_customer_claim(t)
    ]
    claim_by_order: dict[str, Ticket] = {}
    for claim in claims:
        claim_by_order.setdefault(str(claim.order_code), claim)

    suggestions = []
    for order in orders:
        claim = claim_by_order.get(str(order.order_code))
        created_at = getattr(order, "created_at", None)
        suggestions.append(
            {
                "order_code": str(order.order_code),
                "total": int(order.total),
                "created_at": created_at.isoformat() if created_at is not None else None,
                "claim_code": str(claim.code) if claim is not None else None,
            }
        )
    return suggestions, list(claim_by_order.values())


async def _create_unmatched_transfer_ticket(
    session: AsyncSession,
    *,
    tx_ref: str,
    amount: int,
    content: str,
    parsed_order_code: str | None,
) -> str:
    """Báo chủ shop khoản tiền vào không khớp đơn nào (khách ghi sai/thiếu nội dung CK).
    Phiếu không gắn `order_code` nên không bao giờ hiện trong phiên chat của khách."""
    shown_content = content[:_UNMATCHED_CONTENT_MAX]
    code_note = (
        f" (mã {parsed_order_code} không tồn tại)" if parsed_order_code is not None else ""
    )
    candidate_orders, open_claims = await _suggest_orders_for_unmatched(session, amount=amount)
    if candidate_orders:
        hints = ", ".join(
            f"{c['order_code']} (khách đã báo chuyển, {c['claim_code']})"
            if c["claim_code"]
            else c["order_code"]
            for c in candidate_orders
        )
        suggestion_note = f" Đơn đang chờ cùng số tiền: {hints}."
    else:
        suggestion_note = " Chưa thấy đơn đang chờ nào cùng số tiền trong 48 giờ qua."
    summary = (
        f"Ngân hàng báo có {_fmt_vnd(amount)} (mã GD {tx_ref}) nhưng nội dung chuyển khoản "
        f'"{shown_content}" không khớp đơn hàng nào{code_note}. Cần chủ shop đối chiếu, '
        "gán vào đúng đơn (assign_order_code) hoặc hoàn tiền cho khách."
        f"{suggestion_note}"
    )
    now_iso = datetime.now(UTC).isoformat()
    ticket = Ticket(
        code=f"PENDING-{uuid4().hex[:16]}",
        kind="approval",
        order_code=None,
        status="pending",
        priority="high",
        summary=summary,
        payload={
            "approval_kind": "receipt_review",
            "requested_discount_pct": None,
            UNMATCHED_TRANSFER_KEY: True,
            "transfer": {
                "tx_ref": tx_ref,
                "amount": int(amount),
                "content": shown_content,
                "received_at": now_iso,
            },
            "candidate_orders": candidate_orders,
        },
        comments=[{"text": summary, "created_at": now_iso}],
    )
    session.add(ticket)
    await session.flush()
    ticket.code = format_approval_code(ticket.id)

    # The customer may have reported "I already paid" before this transfer arrived: attach it
    # to their claim so the owner sees the match from either ticket. Never auto-approved.
    candidate = {
        "approval_code": str(ticket.code),
        "tx_ref": tx_ref,
        "amount": int(amount),
        "received_at": now_iso,
    }
    for claim in open_claims:
        claim_payload = dict(claim.payload or {})
        existing = list(claim_payload.get("candidate_transfers") or [])
        if any(c.get("tx_ref") == tx_ref for c in existing):
            continue
        claim_payload["candidate_transfers"] = [*existing, candidate]
        claim.payload = claim_payload
        claim.comments = [
            *list(claim.comments or []),
            {
                "text": (
                    f"Có khoản {_fmt_vnd(amount)} chưa khớp nội dung vừa về (mã GD {tx_ref}, "
                    f"{ticket.code}); chủ shop đối chiếu rồi gán vào đơn này."
                ),
                "created_at": now_iso,
            },
        ]
    await session.flush()
    return str(ticket.code)


async def list_unmatched_transfer_candidates(
    session: AsyncSession,
    *,
    amount: int,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Các khoản tiền chưa khớp (phiếu đang chờ) có đúng số tiền này, mới nhất trước.
    Chỉ dùng nội bộ cho chủ shop đối chiếu, không đưa vào lời thoại/artifact của khách."""
    rows = (
        await session.execute(
            select(Ticket)
            .where(
                Ticket.kind == "approval",
                Ticket.status.in_(AWAITING_APPROVAL_STATUSES),
                Ticket.order_code.is_(None),
            )
            .order_by(Ticket.id.desc())
            .limit(_CANDIDATE_SCAN_LIMIT)
        )
    ).scalars().all()
    candidates: list[dict[str, Any]] = []
    for ticket in rows:
        payload = ticket.payload or {}
        transfer = payload.get("transfer") or {}
        if not payload.get(UNMATCHED_TRANSFER_KEY) or transfer.get("amount") != int(amount):
            continue
        candidates.append(
            {
                "approval_code": str(ticket.code),
                "tx_ref": transfer.get("tx_ref"),
                "amount": int(amount),
                "received_at": transfer.get("received_at"),
            }
        )
        if len(candidates) >= limit:
            break
    return candidates


async def reconcile_incoming_transfer_in_session(
    session: AsyncSession,
    *,
    tx_ref: str,
    transfer_amount: int,
    content: str,
    code_hint: str | None = None,
) -> dict[str, Any]:
    """Đối soát nguyên tử giao dịch tiền vào từ Webhook ngân hàng / SePay.
    Thứ tự khóa dòng bắt buộc đồng nhất với approvals.py: Ticket (theo id) -> Order
    để triệt tiêu nguy cơ deadlock AB-BA khi chủ shop duyệt phiếu đồng thời với Webhook.
    """
    clean_tx_ref = (tx_ref or "").strip()[:128]
    if not clean_tx_ref:
        raise ValueError("MISSING_TX_REF")
    if isinstance(transfer_amount, bool) or not isinstance(transfer_amount, int):
        raise ValueError("INVALID_TRANSFER_AMOUNT")
    if transfer_amount <= 0:
        raise ValueError("NON_POSITIVE_TRANSFER_AMOUNT")

    clean_content = (content or "").strip()
    parsed_order_code = extract_order_code_from_transfer(clean_content, code_hint)

    async with session.begin():
        locked_tickets: list[Ticket] = []
        order: Order | None = None
        if parsed_order_code is not None:
            # Serialize concurrent transfers for the SAME order before reading its tickets:
            # under READ COMMITTED, `SELECT ... FOR UPDATE` on zero rows locks nothing, so two
            # parallel webhooks would both see no approval ticket and create duplicates.
            # Only webhooks take this lock (approvals.py does not), so the Ticket -> Order
            # row-lock order is unchanged and no AB-BA deadlock is introduced.
            await session.execute(
                select(
                    func.pg_advisory_xact_lock(
                        func.hashtext(f"order_payment:{parsed_order_code}")
                    )
                )
            )
            # Lock awaiting approval tickets FIRST (by Ticket.id asc) before locking Order
            # so lock acquisition order matches approvals.py (Ticket -> Order -> Product).
            locked_tickets = list(
                (
                    await session.execute(
                        select(Ticket)
                        .where(
                            Ticket.kind == "approval",
                            Ticket.status.in_(AWAITING_APPROVAL_STATUSES),
                            Ticket.order_code == parsed_order_code,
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
                    select(Order)
                    .where(Order.order_code == parsed_order_code)
                    .with_for_update()
                )
            ).scalars().first()

        effective_order_code = order.order_code if order is not None else (
            parsed_order_code or "UNMATCHED"
        )
        risk_status = "valid"
        risk_reason = ""

        if order is None:
            risk_status = "unmatched"
            risk_reason = "Không tìm thấy đơn hàng khớp mã trong nội dung chuyển khoản."
        else:
            current_order_status = str(getattr(order, "order_status", "") or "")
            current_payment_status = str(getattr(order, "payment_status", "") or "")
            expected_total = int(order.total)

            if current_order_status in {"refund_approved", "cancelled"}:
                risk_status = "refund_needed"
                risk_reason = (
                    f"Đơn {order.order_code} đã ở trạng thái {current_order_status} "
                    "nhưng phát sinh giao dịch chuyển khoản mới."
                )
            elif current_payment_status == "paid":
                risk_status = "overpaid"
                risk_reason = (
                    f"Đơn {order.order_code} đã thanh toán trước đó, nhận thêm "
                    f"{transfer_amount:,}₫."
                )
            elif transfer_amount != expected_total:
                risk_status = "amount_mismatch"
                risk_reason = (
                    f"Số tiền nhận ({transfer_amount:,}₫) lệch với tổng đơn "
                    f"({expected_total:,}₫)."
                )

        ins_stmt = (
            pg_insert(PaymentReceipt)
            .values(
                order_code=effective_order_code,
                tx_ref=clean_tx_ref,
                amount=transfer_amount,
                content=clean_content,
                risk_status=risk_status,
                risk_reason=risk_reason,
            )
            .on_conflict_do_nothing(index_elements=[PaymentReceipt.tx_ref])
            .returning(PaymentReceipt.id)
        )
        inserted_id = (await session.execute(ins_stmt)).scalars().first()
        if inserted_id is None:
            return {
                "ok": True,
                "duplicate": True,
                "tx_ref": clean_tx_ref,
                "order_code": order.order_code if order is not None else parsed_order_code,
                "order_updated": False,
                "payment_status": order.payment_status if order is not None else None,
                "order_status": order.order_status if order is not None else None,
                "risk_status": "duplicate",
                "approval_code": None,
                "message": f"Giao dịch {clean_tx_ref} đã được xử lý trước đó.",
            }

        order_updated = False
        approval_code: str | None = None

        if order is None:
            approval_code = await _create_unmatched_transfer_ticket(
                session,
                tx_ref=clean_tx_ref,
                amount=transfer_amount,
                content=clean_content,
                parsed_order_code=parsed_order_code,
            )
        else:
            if risk_status == "valid":
                prior_payment_status = str(getattr(order, "payment_status", "") or "")
                order.payment_status = "paid"
                if order.order_status == "created":
                    order.order_status = "confirmed"
                order_updated = True

                # If an earlier partial/mismatch transfer left an open receipt_review ticket,
                # keep that ticket OPEN for owner review of the extra partial transfer rather
                # than silently auto-approving and hiding the excess money.
                open_reviews = [
                    t
                    for t in locked_tickets
                    if (t.payload or {}).get("approval_kind") == "receipt_review"
                    and not bool((t.payload or {}).get("excess_transfer", False))
                ]
                now_iso = datetime.now(UTC).isoformat()
                has_non_webhook_review = any(
                    not bool((t.payload or {}).get("awaiting_bank_webhook", False))
                    for t in open_reviews
                )
                if prior_payment_status == "review_required" and has_non_webhook_review:
                    for rev_ticket in open_reviews:
                        rev_ticket.comments = [
                            *list(rev_ticket.comments or []),
                            {
                                "text": (
                                    f"Đơn đã nhận thêm giao dịch đủ tiền ({clean_tx_ref}) và "
                                    "chuyển sang paid; giữ phiếu mở để kiểm tra khoản chuyển trước."
                                ),
                                "created_at": now_iso,
                            },
                        ]
                        approval_code = str(rev_ticket.code)
                else:
                    for rev_ticket in open_reviews:
                        rev_ticket.status = "approved"
                        payload = dict(rev_ticket.payload or {})
                        payload["reviewer_note"] = (
                            f"Tự động xác nhận từ ngân hàng ({clean_tx_ref})"
                        )
                        payload["reviewed_at"] = now_iso
                        rev_ticket.payload = payload
                        rev_ticket.comments = [
                            *list(rev_ticket.comments or []),
                            {
                                "text": f"Hệ thống tự động gạch nợ đủ tiền ({clean_tx_ref}).",
                                "created_at": now_iso,
                            },
                        ]
            elif risk_status == "amount_mismatch":
                order.payment_status = "review_required"
                order_updated = True
                amt_fmt = f"{transfer_amount:,}₫".replace(",", ".")
                exp_fmt = f"{int(order.total):,}₫".replace(",", ".")
                approval_code = await _upsert_payment_approval_ticket(
                    session,
                    locked_tickets=locked_tickets,
                    order_code=order.order_code,
                    approval_kind="receipt_review",
                    summary=(
                        f"Ngân hàng báo có {amt_fmt} (mã GD {clean_tx_ref}) lệch với "
                        f"tổng đơn {order.order_code} ({exp_fmt}). Cần chủ shop kiểm tra."
                    ),
                )
            elif risk_status == "overpaid":
                amt_fmt = f"{transfer_amount:,}₫".replace(",", ".")
                # Tag excess_transfer=True on receipt_review so neither approving nor rejecting
                # can downgrade order status/payment_status or trigger stock restoration.
                approval_code = await _upsert_payment_approval_ticket(
                    session,
                    locked_tickets=locked_tickets,
                    order_code=order.order_code,
                    approval_kind="receipt_review",
                    summary=(
                        f"Đơn {order.order_code} đã thanh toán nhưng nhận thêm {amt_fmt} "
                        f"(mã GD {clean_tx_ref}). Cần kiểm tra hoàn khoản chuyển dư."
                    ),
                    excess_transfer=True,
                )
            elif risk_status == "refund_needed":
                amt_fmt = f"{transfer_amount:,}₫".replace(",", ".")
                approval_code = await _upsert_payment_approval_ticket(
                    session,
                    locked_tickets=locked_tickets,
                    order_code=order.order_code,
                    approval_kind="receipt_review",
                    summary=(
                        f"Đơn {order.order_code} đã hủy/hoàn nhưng khách chuyển khoản {amt_fmt} "
                        f"(mã GD {clean_tx_ref}). Cần hoàn tiền lại cho khách."
                    ),
                    excess_transfer=True,
                )

        await session.flush()
        final_payment_status = order.payment_status if order is not None else None
        final_order_status = order.order_status if order is not None else None
        matched_code = order.order_code if order is not None else parsed_order_code

    if risk_status == "valid" and matched_code:
        msg = (
            f"Đã xác nhận thanh toán đơn {matched_code} và chuyển sang chuẩn bị giao hàng."
        )
    elif risk_status == "unmatched":
        msg = (
            "Đã ghi nhận biến động số dư nhưng chưa khớp mã đơn DH-xxxx; "
            f"đã tạo {approval_code} để chủ shop đối chiếu."
        )
    else:
        msg = f"Đã ghi nhận giao dịch {clean_tx_ref} ở trạng thái {risk_status}."

    return {
        "ok": True,
        "duplicate": False,
        "tx_ref": clean_tx_ref,
        "order_code": matched_code,
        "order_updated": order_updated,
        "payment_status": final_payment_status,
        "order_status": final_order_status,
        "risk_status": risk_status,
        "approval_code": approval_code,
        "message": msg,
    }


async def reconcile_incoming_transfer(
    *,
    tx_ref: str,
    transfer_amount: int,
    content: str,
    code_hint: str | None = None,
) -> dict[str, Any]:
    async with SessionLocal() as session:
        return await reconcile_incoming_transfer_in_session(
            session,
            tx_ref=tx_ref,
            transfer_amount=transfer_amount,
            content=content,
            code_hint=code_hint,
        )
