import logging
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import func, or_, select, update

from app.db import SessionLocal
from app.models import Order, PaymentReceipt, Product, Ticket
from app.schemas import (
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    ApprovalItemOut,
    ApprovalsListResponse,
)
from app.services.approval_core import (
    AWAITING_APPROVAL_STATUSES,
    VALID_APPROVAL_STATUSES,
    compute_discounted_order_totals,
    compute_order_updates_for_decision,
    normalize_approval_code,
    normalize_approval_kind,
)
from app.services.approval_notify import (
    DecisionNotice,
    stage_decision_notices,
    sync_agent_memory,
)
from app.services.owner_auth import require_owner
from app.services.payment_webhook_core import (
    UNMATCHED_TRANSFER_KEY,
    extract_order_code_from_transfer,
    is_open_customer_claim,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/approvals", tags=["approvals"], dependencies=[Depends(require_owner)]
)


def _serialize_approval(ticket: Ticket) -> ApprovalItemOut:
    payload = dict(ticket.payload or {})
    created_iso = (
        ticket.created_at.isoformat()
        if ticket.created_at is not None
        else datetime.now(UTC).isoformat()
    )
    return ApprovalItemOut(
        id=ticket.id,
        code=ticket.code,
        approval_kind=str(payload.get("approval_kind") or "b2b_discount"),
        order_code=ticket.order_code,
        status=ticket.status,
        priority=ticket.priority,
        summary=ticket.summary,
        requested_discount_pct=payload.get("requested_discount_pct"),
        approved_discount_pct=payload.get("approved_discount_pct"),
        reviewer_note=payload.get("reviewer_note"),
        reviewed_at=payload.get("reviewed_at"),
        comments=list(ticket.comments or []),
        created_at=created_iso,
        transfer=payload.get("transfer") if payload.get(UNMATCHED_TRANSFER_KEY) else None,
        candidate_transfers=list(payload.get("candidate_transfers") or []),
        candidate_orders=list(payload.get("candidate_orders") or []),
    )


async def _open_candidate_transfer_codes(session: Any, payload: dict[str, Any]) -> list[str]:
    codes = {
        str(c["approval_code"])
        for c in payload.get("candidate_transfers") or []
        if isinstance(c, dict) and c.get("approval_code")
    }
    if not codes:
        return []
    rows = (
        await session.execute(
            select(Ticket).where(
                Ticket.kind == "approval",
                Ticket.code.in_(sorted(codes)),
                Ticket.status.in_(AWAITING_APPROVAL_STATUSES),
            )
        )
    ).scalars().all()
    return sorted(
        str(t.code) for t in rows if t.code in codes and t.status in AWAITING_APPROVAL_STATUSES
    )


async def _drop_stale_candidates(session: Any, items: list[ApprovalItemOut]) -> None:
    """Candidate lists are snapshots taken when a ticket was written. At read time keep only
    transfers whose unmatched ticket is still awaiting a decision and orders still waiting for
    payment, so an already assigned/refunded transfer or paid order never misleads the owner.
    Read-only: no row locks are taken."""
    ap_codes = {
        str(c["approval_code"])
        for item in items
        for c in item.candidate_transfers
        if c.get("approval_code")
    }
    order_codes = {
        str(c["order_code"]) for item in items for c in item.candidate_orders if c.get("order_code")
    }
    open_codes: set[str] = set()
    if ap_codes:
        open_codes = {
            str(t.code)
            for t in (
                await session.execute(
                    select(Ticket).where(
                        Ticket.kind == "approval",
                        Ticket.code.in_(sorted(ap_codes)),
                        Ticket.status.in_(AWAITING_APPROVAL_STATUSES),
                    )
                )
            )
            .scalars()
            .all()
            if t.code in ap_codes and t.status in AWAITING_APPROVAL_STATUSES
        }
    pending_codes: set[str] = set()
    if order_codes:
        pending_codes = {
            str(o.order_code)
            for o in (
                await session.execute(
                    select(Order).where(Order.order_code.in_(sorted(order_codes)))
                )
            )
            .scalars()
            .all()
            if o.order_code in order_codes
            and o.payment_status == "pending"
            and o.order_status == "created"
        }
    # Customer claims filed after the snapshot was taken are reflected too.
    claim_by_order: dict[str, str] = {}
    if pending_codes:
        for t in (
            await session.execute(
                select(Ticket)
                .where(
                    Ticket.kind == "approval",
                    Ticket.status.in_(AWAITING_APPROVAL_STATUSES),
                    Ticket.order_code.in_(sorted(pending_codes)),
                )
                .order_by(Ticket.id.asc())
            )
        ).scalars().all():
            if t.order_code in pending_codes and is_open_customer_claim(t):
                claim_by_order.setdefault(str(t.order_code), str(t.code))
    for item in items:
        item.candidate_transfers = [
            c for c in item.candidate_transfers if c.get("approval_code") in open_codes
        ]
        item.candidate_orders = [
            {**c, "claim_code": claim_by_order.get(str(c["order_code"]))}
            for c in item.candidate_orders
            if c.get("order_code") in pending_codes
        ]


@router.get("", response_model=ApprovalsListResponse)
async def list_approvals(
    status: str | None = Query(default=None, description="Lọc theo pending | approved | rejected"),
    approval_kind: str | None = Query(
        default=None, description="Lọc theo b2b_discount | receipt_review | refund_exception"
    ),
    limit: int = Query(default=20, ge=1, le=100),
) -> ApprovalsListResponse:
    filters: list[Any] = [Ticket.kind == "approval"]

    if status is not None and status.strip():
        norm_status = status.strip().lower()
        if norm_status not in VALID_APPROVAL_STATUSES:
            raise HTTPException(
                status_code=400,
                detail="Trạng thái không hợp lệ (chỉ hỗ trợ pending | open | approved | rejected).",
            )
        if norm_status in AWAITING_APPROVAL_STATUSES:
            filters.append(Ticket.status.in_(AWAITING_APPROVAL_STATUSES))
        else:
            filters.append(Ticket.status == norm_status)

    if approval_kind is not None and approval_kind.strip():
        try:
            norm_kind = normalize_approval_kind(approval_kind)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Loại yêu cầu không hợp lệ "
                    "(b2b_discount | receipt_review | refund_exception)."
                ),
            ) from exc
        if norm_kind == "b2b_discount":
            filters.append(
                or_(
                    Ticket.payload["approval_kind"].astext == "b2b_discount",
                    Ticket.payload["approval_kind"].astext.is_(None),
                )
            )
        else:
            filters.append(Ticket.payload["approval_kind"].astext == norm_kind)

    count_stmt = select(func.count(Ticket.id)).where(*filters)
    list_stmt = select(Ticket).where(*filters).order_by(Ticket.id.desc()).limit(limit)
    async with SessionLocal() as session:
        total = int((await session.execute(count_stmt)).scalar_one())
        rows = list((await session.execute(list_stmt)).scalars().all())
        items = [_serialize_approval(row) for row in rows]
        await _drop_stale_candidates(session, items)

    return ApprovalsListResponse(items=items, total=total)


def _fmt_vnd(amount: int) -> str:
    return f"{int(amount):,}₫".replace(",", ".")


async def _settle_unmatched_transfer(
    session: Any,
    *,
    ticket: Ticket,
    transfer: dict[str, Any],
    raw_order_code: str | None,
    now_iso: str,
) -> list[Ticket]:
    """Gán khoản tiền chưa khớp vào đơn chủ shop chọn và gạch nợ đơn đó.

    Thứ tự khóa: phiếu AP này (đã khóa) -> advisory lock theo đơn -> các phiếu chờ của đơn ->
    Order, khớp thứ tự của webhook (advisory -> tickets -> order) nên không sinh deadlock.
    """
    # Accept owner input like 'DH-0037', 'dh0037' or 'DH-37'.
    order_code = extract_order_code_from_transfer(raw_order_code) if raw_order_code else None
    if order_code is None:
        raise HTTPException(
            status_code=400,
            detail=(
                "Cần truyền assign_order_code (dạng DH-xxxx) để gán giao dịch chưa khớp "
                "vào đúng đơn hàng."
            ),
        )
    raw_amount = transfer.get("amount")
    tx_ref = str(transfer.get("tx_ref") or "")
    if isinstance(raw_amount, bool) or not isinstance(raw_amount, int) or not tx_ref:
        raise HTTPException(
            status_code=409, detail="Phiếu thiếu thông tin giao dịch, không thể gán tự động."
        )

    await session.execute(
        select(func.pg_advisory_xact_lock(func.hashtext(f"order_payment:{order_code}")))
    )
    order_tickets = list(
        (
            await session.execute(
                select(Ticket)
                .where(
                    Ticket.kind == "approval",
                    Ticket.status.in_(AWAITING_APPROVAL_STATUSES),
                    Ticket.order_code == order_code,
                    Ticket.id != ticket.id,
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
            select(Order).where(Order.order_code == order_code).with_for_update()
        )
    ).scalars().first()
    if order is None:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy đơn hàng {order_code}.")

    prev_order_status = str(getattr(order, "order_status", "") or "")
    prev_payment_status = str(getattr(order, "payment_status", "") or "")
    if prev_order_status in {"refund_approved", "cancelled"}:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Đơn {order_code} đã ở trạng thái {prev_order_status}; hãy từ chối phiếu và "
                "hoàn tiền cho khách."
            ),
        )
    if prev_payment_status == "paid":
        raise HTTPException(
            status_code=409,
            detail=(
                f"Đơn {order_code} đã thanh toán trước đó; nếu đây là tiền chuyển dư hãy từ chối "
                "phiếu và hoàn tiền cho khách."
            ),
        )
    if int(order.total) != int(raw_amount):
        raise HTTPException(
            status_code=409,
            detail=(
                f"Số tiền giao dịch {_fmt_vnd(raw_amount)} lệch với tổng đơn {order_code} "
                f"({_fmt_vnd(order.total)}). Kiểm tra lại mã đơn trước khi gán."
            ),
        )

    order.payment_status = "paid"
    if prev_order_status == "created":
        order.order_status = "confirmed"
    ticket.order_code = order_code
    await session.execute(
        update(PaymentReceipt)
        .where(PaymentReceipt.tx_ref == tx_ref)
        .values(
            order_code=order_code,
            risk_status="valid",
            risk_reason=f"Chủ shop gán thủ công vào {order_code} qua {ticket.code}.",
        )
    )

    auto_settled: list[Ticket] = []
    for other in order_tickets:
        other_payload = dict(other.payload or {})
        if other_payload.get("approval_kind") != "receipt_review" or other_payload.get(
            "excess_transfer"
        ):
            continue
        if prev_payment_status == "review_required":
            # An earlier wrong-amount transfer is still unresolved: keep its review open so
            # that money gets refunded instead of being silently closed.
            other.comments = [
                *list(other.comments or []),
                {
                    "text": (
                        f"Đơn đã được gạch nợ bằng giao dịch {tx_ref} qua {ticket.code}; "
                        "giữ phiếu mở để xử lý khoản chuyển trước đó."
                    ),
                    "created_at": now_iso,
                },
            ]
            continue
        other.status = "approved"
        other_payload["reviewer_note"] = (
            f"Tự động đóng: đã gán giao dịch {tx_ref} qua {ticket.code}"
        )
        other_payload["reviewed_at"] = now_iso
        other.payload = other_payload
        other.comments = [
            *list(other.comments or []),
            {
                "text": f"Đã đối chiếu và gạch nợ bằng giao dịch {tx_ref} ({ticket.code}).",
                "created_at": now_iso,
            },
        ]
        auto_settled.append(other)
    return auto_settled


async def _decide_approval(
    code: str,
    decision: Literal["approved", "rejected"],
    req: ApprovalDecisionRequest | None,
    background_tasks: BackgroundTasks | None = None,
) -> ApprovalDecisionResponse:
    norm_code = normalize_approval_code(code)
    if norm_code is None:
        raise HTTPException(status_code=400, detail="Mã yêu cầu duyệt phải có dạng AP-xxxx.")

    note = (
        req.reviewer_note.strip()
        if req is not None and req.reviewer_note and req.reviewer_note.strip()
        else None
    )

    async with SessionLocal() as session:
        async with session.begin():
            ticket = (
                await session.execute(
                    select(Ticket)
                    .where(Ticket.code == norm_code, Ticket.kind == "approval")
                    .with_for_update()
                )
            ).scalars().first()

            if ticket is None:
                raise HTTPException(
                    status_code=404, detail=f"Không tìm thấy yêu cầu duyệt {norm_code}."
                )
            if ticket.status not in AWAITING_APPROVAL_STATUSES:
                raise HTTPException(
                    status_code=409,
                    detail=f"Yêu cầu {norm_code} đã được xử lý trước đó ({ticket.status}).",
                )

            now_iso = datetime.now(UTC).isoformat()
            payload = dict(ticket.payload or {})
            approval_kind = str(payload.get("approval_kind") or "b2b_discount")
            payload["reviewer_note"] = note
            payload["reviewed_at"] = now_iso
            # An unmatched bank transfer is settled against the order the owner picks; every
            # guard runs before anything is mutated, so a refused assignment changes nothing.
            is_unmatched_transfer = bool(payload.get(UNMATCHED_TRANSFER_KEY))
            if not is_unmatched_transfer and req is not None and req.assign_order_code:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "assign_order_code chỉ dùng khi duyệt phiếu giao dịch chưa khớp "
                        f"(có trường transfer); {norm_code} không phải loại này."
                    ),
                )
            if (
                decision == "approved"
                and approval_kind == "receipt_review"
                and ticket.order_code
                and is_open_customer_claim(ticket)
            ):
                # Approving a customer's "I already paid" claim directly would mark the order
                # paid while a matching bank transfer stays unlinked (and may get refunded).
                open_transfers = await _open_candidate_transfer_codes(session, payload)
                if open_transfers:
                    codes_text = ", ".join(open_transfers)
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"Đơn {ticket.order_code} còn khoản tiền chưa khớp đang chờ "
                            f"({codes_text}). Hãy duyệt phiếu đó kèm "
                            f'{{"assign_order_code": "{ticket.order_code}"}} để gắn tiền vào đơn; '
                            "nếu khoản đó không phải của đơn này, xử lý (từ chối/hoàn tiền) "
                            "phiếu đó trước."
                        ),
                    )
            order_updated = False
            auto_settled_tickets: list[Ticket] = []
            if is_unmatched_transfer and decision == "approved":
                auto_settled_tickets = await _settle_unmatched_transfer(
                    session,
                    ticket=ticket,
                    transfer=dict(payload.get("transfer") or {}),
                    raw_order_code=req.assign_order_code if req is not None else None,
                    now_iso=now_iso,
                )
                order_updated = True
            effective_discount_pct: int | None = None
            if decision == "approved" and approval_kind == "b2b_discount":
                raw_pct = (
                    req.approved_discount_pct
                    if req is not None and req.approved_discount_pct is not None
                    else payload.get("requested_discount_pct")
                )
                if raw_pct is None:
                    raise HTTPException(
                        status_code=400,
                        detail="Cần nhập mức chiết khấu (1%–50%) khi duyệt phiếu chiết khấu sỉ.",
                    )
                effective_discount_pct = int(raw_pct)
                payload["approved_discount_pct"] = effective_discount_pct

            decision_label = "Đã duyệt" if decision == "approved" else "Đã từ chối"
            comment_text = f"{decision_label}: {note}" if note else decision_label
            ticket.status = decision
            ticket.payload = payload
            ticket.comments = [
                *list(ticket.comments or []),
                {"text": comment_text, "created_at": now_iso},
            ]

            if is_unmatched_transfer:
                pass  # Settled above (approve) or simply closed (reject): no other order change.
            elif (
                approval_kind == "b2b_discount"
                and decision == "approved"
                and effective_discount_pct is not None
                and ticket.order_code
            ):
                order = (
                    await session.execute(
                        select(Order)
                        .where(Order.order_code == ticket.order_code)
                        .with_for_update()
                    )
                ).scalars().first()
                if (
                    order is not None
                    and order.payment_status == "pending"
                    and str(getattr(order, "order_status", "") or "")
                    not in {"refund_approved", "cancelled"}
                ):
                    new_discount, new_total = compute_discounted_order_totals(
                        order.subtotal, effective_discount_pct
                    )
                    order.discount = new_discount
                    order.total = new_total
                    order_updated = True
            else:
                order_updates = compute_order_updates_for_decision(approval_kind, decision)
                if order_updates and ticket.order_code:
                    order = (
                        await session.execute(
                            select(Order)
                            .where(Order.order_code == ticket.order_code)
                            .with_for_update()
                        )
                    ).scalars().first()
                    if order is not None:
                        previous_order_status = str(getattr(order, "order_status", "") or "")
                        previous_payment_status = str(getattr(order, "payment_status", "") or "")
                        is_terminal_refunded = previous_order_status in {
                            "refund_approved",
                            "cancelled",
                        }
                        is_excess_transfer = bool(
                            (ticket.payload or {}).get("excess_transfer", False)
                        )
                        if is_excess_transfer or (
                            approval_kind == "receipt_review"
                            and (
                                is_terminal_refunded
                                or previous_payment_status == "paid"
                                or previous_order_status in {"shipping", "delivered"}
                            )
                        ):
                            order_updated = False
                        else:
                            if (
                                approval_kind == "refund_exception"
                                and decision == "approved"
                                and not is_terminal_refunded
                            ):
                                prior_approved_refund = (
                                    await session.execute(
                                        select(Ticket.id)
                                        .where(
                                            Ticket.kind == "approval",
                                            Ticket.order_code == ticket.order_code,
                                            Ticket.status == "approved",
                                            Ticket.id != ticket.id,
                                            Ticket.payload["approval_kind"].astext
                                            == "refund_exception",
                                        )
                                        .limit(1)
                                    )
                                ).scalars().first()
                                if prior_approved_refund is None:
                                    restore_qty_by_sku: dict[str, int] = {}
                                    for raw_item in list(getattr(order, "items", None) or []):
                                        if not isinstance(raw_item, dict):
                                            continue
                                        sku = str(raw_item.get("sku", "")).strip().upper()
                                        raw_qty = raw_item.get("qty", 0)
                                        if (
                                            sku
                                            and not isinstance(raw_qty, bool)
                                            and isinstance(raw_qty, int)
                                            and raw_qty > 0
                                        ):
                                            restore_qty_by_sku[sku] = (
                                                restore_qty_by_sku.get(sku, 0) + raw_qty
                                            )
                                    if restore_qty_by_sku:
                                        sorted_skus = sorted(restore_qty_by_sku)
                                        locked_products = list(
                                            (
                                                await session.execute(
                                                    select(Product)
                                                    .where(Product.sku.in_(sorted_skus))
                                                    .order_by(Product.sku)
                                                    .with_for_update()
                                                )
                                            )
                                            .scalars()
                                            .all()
                                        )
                                        for prod in locked_products:
                                            prod.stock += restore_qty_by_sku.get(prod.sku, 0)
                            for field, value in order_updates.items():
                                setattr(order, field, value)
                            order_updated = True

            await session.flush()
            notices: list[DecisionNotice] = []
            for decided_ticket in (ticket, *auto_settled_tickets):
                notice_code = decided_ticket.code
                try:
                    # Keep the decision and order changes outside the notification savepoint.
                    async with session.begin_nested():
                        staged = await stage_decision_notices(session, decided_ticket)
                        await session.flush()
                except Exception:
                    logger.warning("Failed to stage customer notice for %s", notice_code,
                                   exc_info=True)
                    await session.refresh(decided_ticket)
                else:
                    notices.extend(staged)
            approval_out = _serialize_approval(ticket)
            await _drop_stale_candidates(session, [approval_out])

    if background_tasks is not None:
        background_tasks.add_task(sync_agent_memory, notices)
    else:
        await sync_agent_memory(notices)

    verb = "đã duyệt" if decision == "approved" else "đã từ chối"
    return ApprovalDecisionResponse(
        ok=True,
        approval=approval_out,
        order_updated=order_updated,
        message=f"Chủ shop {verb} yêu cầu {norm_code}.",
        customer_notified_sessions=len({n.session_id for n in notices}),
    )


@router.post("/{code}/approve", response_model=ApprovalDecisionResponse)
async def approve_request(
    code: str,
    background_tasks: BackgroundTasks,
    req: ApprovalDecisionRequest | None = None,
) -> ApprovalDecisionResponse:
    return await _decide_approval(
        code=code, decision="approved", req=req, background_tasks=background_tasks
    )


@router.post("/{code}/reject", response_model=ApprovalDecisionResponse)
async def reject_request(
    code: str,
    background_tasks: BackgroundTasks,
    req: ApprovalDecisionRequest | None = None,
) -> ApprovalDecisionResponse:
    return await _decide_approval(
        code=code, decision="rejected", req=req, background_tasks=background_tasks
    )
