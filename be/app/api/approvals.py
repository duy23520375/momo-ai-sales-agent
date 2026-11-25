from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, or_, select

from app.db import SessionLocal
from app.models import Order, Product, Ticket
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

router = APIRouter(prefix="/api/approvals", tags=["approvals"])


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
    )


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
    return ApprovalsListResponse(items=items, total=total)


async def _decide_approval(
    code: str,
    decision: Literal["approved", "rejected"],
    req: ApprovalDecisionRequest | None,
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
            effective_discount_pct: int | None = None
            if decision == "approved" and approval_kind == "b2b_discount":
                raw_pct = (
                    req.approved_discount_pct
                    if req is not None and req.approved_discount_pct is not None
                    else payload.get("requested_discount_pct")
                )
                if raw_pct is not None:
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

            order_updated = False
            if (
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
            approval_out = _serialize_approval(ticket)

    verb = "đã duyệt" if decision == "approved" else "đã từ chối"
    return ApprovalDecisionResponse(
        ok=True,
        approval=approval_out,
        order_updated=order_updated,
        message=f"Chủ shop {verb} yêu cầu {norm_code}.",
    )


@router.post("/{code}/approve", response_model=ApprovalDecisionResponse)
async def approve_request(
    code: str,
    req: ApprovalDecisionRequest | None = None,
) -> ApprovalDecisionResponse:
    return await _decide_approval(code=code, decision="approved", req=req)


@router.post("/{code}/reject", response_model=ApprovalDecisionResponse)
async def reject_request(
    code: str,
    req: ApprovalDecisionRequest | None = None,
) -> ApprovalDecisionResponse:
    return await _decide_approval(code=code, decision="rejected", req=req)
