"""API Bàn điều hành Chủ shop (/api/admin/*): Auth, Overview, HITL, Orders, Kho & X-Ray."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import Integer, and_, case, cast, exists, func, literal_column, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer, load_only

from app.admin_schemas import (
    AdminApprovalItemOut,
    AdminApprovalOrderContext,
    AdminApprovalReceiptContext,
    AdminApprovalsListResponse,
    AdminAssistantRequest,
    AdminAssistantResponse,
    AdminInventoryItemOut,
    AdminInventoryListResponse,
    AdminOrderOut,
    AdminOrdersListResponse,
    AdminOverviewResponse,
    AdminReceiptRowOut,
    AdminReplacementHint,
    AdminSystemStatus,
    AdminTraceSessionOut,
    AdminTracesResponse,
    AdminTraceTurnOut,
    AdminWarrantyTicketOut,
    AdminWarrantyTicketsResponse,
    DiscountPreviewResponse,
    OwnerAuthConfigResponse,
    OwnerAuthResponse,
    OwnerLoginRequest,
    OwnerOut,
    WarrantyTicketUpdateRequest,
)
from app.api.approvals import _decide_approval, _drop_stale_candidates, _serialize_approval
from app.config import settings
from app.db import get_session
from app.models import (
    ChatMessage,
    ChatSession,
    Customer,
    KBEdge,
    Order,
    PaymentReceipt,
    Product,
    Ticket,
)
from app.rag.retrieve import escape_ilike
from app.schemas import ApprovalDecisionRequest, ApprovalDecisionResponse
from app.services.admin_analytics import (
    EXCLUDED_ORDER_STATUSES,
    answer_query,
    needs_stock,
    order_windows,
    parse_admin_question,
)
from app.services.aftersale_core import normalize_ticket_code
from app.services.approval_core import (
    AWAITING_APPROVAL_STATUSES,
    MAX_B2B_APPROVAL_DISCOUNT_PCT,
    VALID_APPROVAL_STATUSES,
    compute_discounted_order_totals,
    normalize_approval_code,
    normalize_approval_kind,
)
from app.services.owner_auth import (
    CurrentOwner,
    issue_owner_token,
    limit_owner_auth_attempts,
    require_owner,
    verify_owner_credentials,
)
from app.services.payment_webhook_core import UNMATCHED_TRANSFER_KEY
from app.services.pricing_core import ProductLike, compute_quote
from app.services.session_store import serialize_chat_message

router = APIRouter(prefix="/api/admin", tags=["admin"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]
LOW_STOCK_THRESHOLD = 5
VALID_WARRANTY_STATUSES = {"open", "in_progress", "resolved", "closed"}


def _iso_or_now(dt: datetime | None) -> str:
    return dt.isoformat() if dt is not None else datetime.now(UTC).isoformat()


def _serialize_receipt_row(row: PaymentReceipt) -> AdminReceiptRowOut:
    return AdminReceiptRowOut(
        tx_ref=str(row.tx_ref),
        order_code=str(row.order_code),
        amount=int(row.amount),
        content=str(row.content or ""),
        risk_status=str(row.risk_status or "valid"),
        risk_reason=str(row.risk_reason or ""),
        created_at=row.created_at.isoformat() if row.created_at else None,
    )


# ───────────────────────────── Xác thực Chủ shop ─────────────────────────────


@router.get("/auth/config", response_model=OwnerAuthConfigResponse)
async def owner_auth_config() -> OwnerAuthConfigResponse:
    demo_enabled = settings.owner_demo_login_effective
    return OwnerAuthConfigResponse(
        demo_login_enabled=demo_enabled,
        owner_name=settings.owner_name,
        owner_username_hint=settings.owner_username if demo_enabled else None,
    )


@router.post(
    "/auth/login",
    response_model=OwnerAuthResponse,
    dependencies=[Depends(limit_owner_auth_attempts)],
)
async def owner_login(req: OwnerLoginRequest) -> OwnerAuthResponse:
    if not verify_owner_credentials(req.username, req.password):
        raise HTTPException(
            status_code=401,
            detail="Tài khoản hoặc mật khẩu Chủ shop chưa đúng.",
        )
    token = issue_owner_token(auth_mode="password")
    return OwnerAuthResponse(
        token=token,
        owner=OwnerOut(
            username=settings.owner_username,
            name=settings.owner_name,
            auth_mode="password",
        ),
    )


@router.post(
    "/auth/demo",
    response_model=OwnerAuthResponse,
    dependencies=[Depends(limit_owner_auth_attempts)],
)
async def owner_demo_login() -> OwnerAuthResponse:
    if not settings.owner_demo_login_effective:
        raise HTTPException(
            status_code=403,
            detail="Chế độ vào nhanh Chủ shop cho Giám khảo đang tắt ở môi trường này.",
        )
    token = issue_owner_token(auth_mode="demo")
    return OwnerAuthResponse(
        token=token,
        owner=OwnerOut(
            username=settings.owner_username,
            name=settings.owner_name,
            auth_mode="demo",
        ),
    )


@router.get("/me", response_model=OwnerOut)
async def owner_me(owner: CurrentOwner) -> OwnerOut:
    return OwnerOut(username=owner.username, name=owner.name, auth_mode=owner.auth_mode)


# ───────────────────────────── Tổng quan vận hành ─────────────────────────────


async def _admin_overview_sql(session: AsyncSession) -> AdminOverviewResponse:
    """Tổng hợp số liệu vận hành trực tiếp bằng SQL để không nạp cả bảng vào RAM."""
    ap_awaiting = (Ticket.kind == "approval") & Ticket.status.in_(AWAITING_APPROVAL_STATUSES)
    ap_kind = func.coalesce(Ticket.payload["approval_kind"].astext, "b2b_discount")
    t_row = (
        await session.execute(
            select(
                func.count(Ticket.id).filter(ap_awaiting).label("pending_approvals"),
                func.count(Ticket.id)
                .filter(ap_awaiting & (ap_kind == "b2b_discount"))
                .label("pending_b2b"),
                func.count(Ticket.id)
                .filter(ap_awaiting & (ap_kind == "receipt_review"))
                .label("pending_receipt"),
                func.count(Ticket.id)
                .filter(ap_awaiting & (ap_kind == "refund_exception"))
                .label("pending_refund"),
                func.count(Ticket.id)
                .filter(
                    ap_awaiting & (Ticket.payload[UNMATCHED_TRANSFER_KEY].astext == "true")
                )
                .label("unmatched_transfers"),
                func.count(Ticket.id)
                .filter(
                    (Ticket.kind == "warranty") & Ticket.status.in_(("open", "in_progress"))
                )
                .label("open_warranty"),
            )
        )
    ).one()

    active_order = Order.order_status.notin_(("cancelled", "refund_approved"))
    o_row = (
        await session.execute(
            select(
                func.count(Order.id).label("orders_total"),
                func.count(Order.id)
                .filter(active_order & (Order.payment_status == "paid"))
                .label("paid_orders"),
                func.count(Order.id)
                .filter(active_order & (Order.payment_status == "review_required"))
                .label("review_orders"),
                func.count(Order.id)
                .filter(
                    active_order & Order.payment_status.notin_(("paid", "review_required"))
                )
                .label("pending_orders"),
                func.coalesce(
                    func.sum(Order.total).filter(active_order & (Order.payment_status == "paid")),
                    0,
                ).label("paid_revenue"),
                func.coalesce(
                    func.sum(Order.total).filter(
                        active_order & Order.payment_status.notin_(("paid", "review_required"))
                    ),
                    0,
                ).label("pending_revenue"),
            )
        )
    ).one()

    p_row = (
        await session.execute(
            select(
                func.count(Product.sku).label("products_total"),
                func.count(Product.sku).filter(Product.stock <= 0).label("out_of_stock"),
                func.count(Product.sku)
                .filter((Product.stock > 0) & (Product.stock <= LOW_STOCK_THRESHOLD))
                .label("low_stock"),
            )
        )
    ).one()

    sessions_count = int(
        (await session.execute(select(func.count(ChatSession.id)))).scalar_one() or 0
    )

    guard_passed_txt = ChatMessage.trace["guardrail"]["passed"].astext
    guard_retried_txt = ChatMessage.trace["guardrail"]["retried"].astext
    lat_txt = ChatMessage.trace["latency_ms"].astext
    safe_lat = case(
        (lat_txt.op("~")(r"^\d+$"), cast(lat_txt, Integer)),
        else_=None,
    )
    m_row = (
        await session.execute(
            select(
                func.count(ChatMessage.id).label("turns_total"),
                func.count(ChatMessage.id)
                .filter(guard_passed_txt == "true")
                .label("passed"),
                func.count(ChatMessage.id)
                .filter((guard_passed_txt == "true") & (guard_retried_txt == "true"))
                .label("retried"),
                func.count(ChatMessage.id)
                .filter(guard_passed_txt == "false")
                .label("blocked"),
                func.avg(safe_lat).label("avg_latency"),
            ).where(ChatMessage.role == "assistant")
        )
    ).one()

    avg_latency = int(round(float(m_row.avg_latency))) if m_row.avg_latency is not None else 0

    return AdminOverviewResponse(
        pending_approvals_count=int(t_row.pending_approvals or 0),
        pending_b2b_count=int(t_row.pending_b2b or 0),
        pending_receipt_count=int(t_row.pending_receipt or 0),
        pending_refund_count=int(t_row.pending_refund or 0),
        unmatched_transfers_count=int(t_row.unmatched_transfers or 0),
        orders_total_count=int(o_row.orders_total or 0),
        paid_orders_count=int(o_row.paid_orders or 0),
        pending_orders_count=int(o_row.pending_orders or 0),
        review_required_orders_count=int(o_row.review_orders or 0),
        paid_revenue_vnd=int(o_row.paid_revenue or 0),
        pending_revenue_vnd=int(o_row.pending_revenue or 0),
        products_total_count=int(p_row.products_total or 0),
        out_of_stock_count=int(p_row.out_of_stock or 0),
        low_stock_count=int(p_row.low_stock or 0),
        open_warranty_count=int(t_row.open_warranty or 0),
        sessions_total_count=sessions_count,
        turns_total_count=int(m_row.turns_total or 0),
        guardrail_passed_count=int(m_row.passed or 0),
        guardrail_retried_count=int(m_row.retried or 0),
        guardrail_blocked_count=int(m_row.blocked or 0),
        avg_latency_ms=avg_latency,
        system=AdminSystemStatus(
            llm_mode=settings.llm_mode_effective,
            allow_payment_simulation=settings.allow_payment_simulation,
            webhook_configured=bool(settings.payment_webhook_api_key.strip()),
        ),
    )


@router.get(
    "/overview",
    response_model=AdminOverviewResponse,
    dependencies=[Depends(require_owner)],
)
async def admin_overview(session: SessionDep) -> AdminOverviewResponse:
    if isinstance(session, AsyncSession):
        return await _admin_overview_sql(session)

    tickets = list((await session.execute(select(Ticket))).scalars().all())
    orders = list((await session.execute(select(Order))).scalars().all())
    products = list(
        (await session.execute(select(Product).options(defer(Product.embedding)))).scalars().all()
    )
    sessions_count = int(
        (await session.execute(select(func.count(ChatSession.id)))).scalar_one() or 0
    )
    assistant_msgs = list(
        (
            await session.execute(select(ChatMessage).where(ChatMessage.role == "assistant"))
        )
        .scalars()
        .all()
    )

    pending_approvals = 0
    pending_b2b = 0
    pending_receipt = 0
    pending_refund = 0
    unmatched_transfers = 0
    open_warranty = 0
    for t in tickets:
        if t.kind == "approval" and t.status in AWAITING_APPROVAL_STATUSES:
            pending_approvals += 1
            payload = t.payload if isinstance(t.payload, dict) else {}
            kind = str(payload.get("approval_kind") or "b2b_discount")
            if kind == "b2b_discount":
                pending_b2b += 1
            elif kind == "receipt_review":
                pending_receipt += 1
            elif kind == "refund_exception":
                pending_refund += 1
            if payload.get(UNMATCHED_TRANSFER_KEY):
                unmatched_transfers += 1
        elif t.kind == "warranty" and t.status in {"open", "in_progress"}:
            open_warranty += 1

    paid_orders = 0
    pending_orders = 0
    review_required_orders = 0
    paid_revenue = 0
    pending_revenue = 0
    for o in orders:
        o_status = str(o.order_status or "")
        p_status = str(o.payment_status or "")
        total = int(o.total)
        if o_status in {"cancelled", "refund_approved"}:
            continue
        if p_status == "paid":
            paid_orders += 1
            paid_revenue += total
        elif p_status == "review_required":
            review_required_orders += 1
        else:
            pending_orders += 1
            pending_revenue += total

    out_of_stock = sum(1 for p in products if int(p.stock) <= 0)
    low_stock = sum(1 for p in products if 0 < int(p.stock) <= LOW_STOCK_THRESHOLD)

    passed = 0
    retried = 0
    blocked = 0
    latencies: list[int] = []
    for msg in assistant_msgs:
        trace = msg.trace if isinstance(msg.trace, dict) else {}
        guard = trace.get("guardrail")
        if isinstance(guard, dict):
            if guard.get("passed"):
                passed += 1
                if guard.get("retried"):
                    retried += 1
            else:
                blocked += 1
        lat = trace.get("latency_ms")
        if isinstance(lat, int) and not isinstance(lat, bool) and lat >= 0:
            latencies.append(lat)

    avg_latency = int(round(sum(latencies) / len(latencies))) if latencies else 0

    return AdminOverviewResponse(
        pending_approvals_count=pending_approvals,
        pending_b2b_count=pending_b2b,
        pending_receipt_count=pending_receipt,
        pending_refund_count=pending_refund,
        unmatched_transfers_count=unmatched_transfers,
        orders_total_count=len(orders),
        paid_orders_count=paid_orders,
        pending_orders_count=pending_orders,
        review_required_orders_count=review_required_orders,
        paid_revenue_vnd=paid_revenue,
        pending_revenue_vnd=pending_revenue,
        products_total_count=len(products),
        out_of_stock_count=out_of_stock,
        low_stock_count=low_stock,
        open_warranty_count=open_warranty,
        sessions_total_count=sessions_count,
        turns_total_count=len(assistant_msgs),
        guardrail_passed_count=passed,
        guardrail_retried_count=retried,
        guardrail_blocked_count=blocked,
        avg_latency_ms=avg_latency,
        system=AdminSystemStatus(
            llm_mode=settings.llm_mode_effective,
            allow_payment_simulation=settings.allow_payment_simulation,
            webhook_configured=bool(settings.payment_webhook_api_key.strip()),
        ),
    )


# ───────────────────────────── Hàng đợi Phê duyệt HITL & Bill Lab ─────────────────────────────


@router.get(
    "/approvals",
    response_model=AdminApprovalsListResponse,
    dependencies=[Depends(require_owner)],
)
async def admin_list_approvals(
    session: SessionDep,
    status: str | None = Query(default=None),
    approval_kind: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
) -> AdminApprovalsListResponse:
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

    total = int((await session.execute(select(func.count(Ticket.id)).where(*filters))).scalar_one())
    rows = list(
        (
            await session.execute(
                select(Ticket).where(*filters).order_by(Ticket.id.desc()).limit(limit)
            )
        )
        .scalars()
        .all()
    )
    base_items = [_serialize_approval(row) for row in rows]
    await _drop_stale_candidates(session, base_items)

    order_codes = sorted({str(row.order_code) for row in rows if row.order_code})
    tx_refs = sorted(
        {
            str(ref)
            for row in rows
            for ref in [
                (row.payload or {}).get("tx_ref"),
                ((row.payload or {}).get("transfer") or {}).get("tx_ref")
                if isinstance((row.payload or {}).get("transfer"), dict)
                else None,
            ]
            if ref
        }
    )

    orders_by_code: dict[str, Order] = {}
    if order_codes:
        order_rows = (
            await session.execute(select(Order).where(Order.order_code.in_(order_codes)))
        ).scalars().all()
        orders_by_code = {str(o.order_code): o for o in order_rows}

    cust_ids = sorted(
        {int(o.customer_id) for o in orders_by_code.values() if o.customer_id is not None}
    )
    customers_by_id: dict[int, Customer] = {}
    if cust_ids:
        cust_rows = (
            await session.execute(select(Customer).where(Customer.id.in_(cust_ids)))
        ).scalars().all()
        customers_by_id = {int(c.id): c for c in cust_rows}

    draft_skus = sorted(
        {
            str(sku).strip().upper()
            for row in rows
            if not row.order_code and isinstance((row.payload or {}).get("draft_items"), dict)
            for sku in (row.payload or {})["draft_items"]
            if isinstance(sku, str) and sku.strip()
        }
    )
    draft_products_map: dict[str, ProductLike] = {}
    if draft_skus:
        prod_rows = (
            await session.execute(
                select(Product).options(defer(Product.embedding)).where(Product.sku.in_(draft_skus))
            )
        ).scalars().all()
        draft_products_map = {
            str(p.sku).upper(): ProductLike(
                sku=p.sku,
                name=p.name,
                price=p.price,
                stock=p.stock,
                wholesale_min_qty=p.wholesale_min_qty if p.wholesale_min_qty is not None else 10,
                wholesale_discount_pct=(
                    p.wholesale_discount_pct if p.wholesale_discount_pct is not None else 5
                ),
            )
            for p in prod_rows
        }

    receipts_rows: list[PaymentReceipt] = []
    if order_codes or tx_refs:
        rec_filters = []
        if order_codes:
            rec_filters.append(PaymentReceipt.order_code.in_(order_codes))
        if tx_refs:
            rec_filters.append(PaymentReceipt.tx_ref.in_(tx_refs))
        receipts_rows = list(
            (
                await session.execute(
                    select(PaymentReceipt)
                    .where(or_(*rec_filters))
                    .order_by(PaymentReceipt.id.desc())
                )
            )
            .scalars()
            .all()
        )

    enriched: list[AdminApprovalItemOut] = []
    for row, item in zip(rows, base_items, strict=True):
        payload = dict(row.payload or {})
        order_ctx: AdminApprovalOrderContext | None = None
        if item.order_code and item.order_code in orders_by_code:
            ord_row = orders_by_code[item.order_code]
            cust = (
                customers_by_id.get(int(ord_row.customer_id))
                if ord_row.customer_id is not None
                else None
            )
            preview_disc: int | None = None
            preview_tot: int | None = None
            pct_for_preview = item.approved_discount_pct or item.requested_discount_pct
            if (
                item.approval_kind == "b2b_discount"
                and pct_for_preview is not None
                and 1 <= int(pct_for_preview) <= MAX_B2B_APPROVAL_DISCOUNT_PCT
                and str(ord_row.payment_status) == "pending"
            ):
                preview_disc, preview_tot = compute_discounted_order_totals(
                    int(ord_row.subtotal), int(pct_for_preview)
                )
            order_ctx = AdminApprovalOrderContext(
                order_code=str(ord_row.order_code),
                subtotal=int(ord_row.subtotal),
                discount=int(ord_row.discount),
                total=int(ord_row.total),
                payment_method=str(ord_row.payment_method),
                installment_months=ord_row.installment_months,
                payment_status=str(ord_row.payment_status),
                order_status=str(ord_row.order_status),
                customer_name=cust.name if cust else None,
                customer_phone=cust.phone if cust else None,
                customer_type=cust.customer_type if cust else None,
                items=list(ord_row.items or []),
                created_at=ord_row.created_at.isoformat() if ord_row.created_at else None,
                preview_discount_vnd=preview_disc,
                preview_total_vnd=preview_tot,
            )
        elif not item.order_code and isinstance(payload.get("draft_items"), dict):
            raw_basket = [
                {"sku": str(sku), "qty": int(qty)}
                for sku, qty in sorted(payload["draft_items"].items())
                if isinstance(sku, str) and type(qty) is int and qty > 0
            ]
            if raw_basket and draft_products_map:
                base_q = compute_quote(draft_products_map, raw_basket)
                if not base_q["warnings"] and base_q["lines"]:
                    pct_for_preview = item.approved_discount_pct or item.requested_discount_pct
                    preview_disc = None
                    preview_tot = None
                    if (
                        item.approval_kind == "b2b_discount"
                        and pct_for_preview is not None
                        and 1 <= int(pct_for_preview) <= MAX_B2B_APPROVAL_DISCOUNT_PCT
                    ):
                        prev_q = compute_quote(
                            draft_products_map,
                            raw_basket,
                            approved_discount_pct=int(pct_for_preview),
                        )
                        preview_disc = int(prev_q["discount"])
                        preview_tot = int(prev_q["total"])
                    order_ctx = AdminApprovalOrderContext(
                        order_code="Giỏ hàng chờ chốt",
                        subtotal=int(base_q["subtotal"]),
                        discount=int(base_q["discount"]),
                        total=int(base_q["total"]),
                        payment_method="vietqr",
                        installment_months=None,
                        payment_status="pending",
                        order_status="draft",
                        items=list(base_q["lines"]),
                        preview_discount_vnd=preview_disc,
                        preview_total_vnd=preview_tot,
                    )

        receipt_ctx: AdminApprovalReceiptContext | None = None
        if item.approval_kind == "receipt_review":
            raw_ref = payload.get("image_ref")
            image_ref = (
                str(raw_ref).strip()
                if isinstance(raw_ref, str) and raw_ref.strip()
                else None
            )
            tx_ref = (
                str(payload.get("tx_ref"))
                if payload.get("tx_ref")
                else (item.transfer.get("tx_ref") if isinstance(item.transfer, dict) else None)
            )
            matched_receipts = [
                _serialize_receipt_row(r)
                for r in receipts_rows
                if (item.order_code and str(r.order_code) == item.order_code)
                or (tx_ref and str(r.tx_ref) == str(tx_ref))
            ]
            receipt_ctx = AdminApprovalReceiptContext(
                image_ref=image_ref,
                image_url=f"/api/uploads/{image_ref}" if image_ref else None,
                receipt_risk=str(payload["receipt_risk"]) if payload.get("receipt_risk") else None,
                risk_reason=str(payload["risk_reason"]) if payload.get("risk_reason") else None,
                tx_ref=str(tx_ref) if tx_ref else None,
                extracted=dict(payload["extracted"])
                if isinstance(payload.get("extracted"), dict)
                else None,
                ledger_rows=matched_receipts,
            )

        enriched.append(
            AdminApprovalItemOut(
                **item.model_dump(),
                order_context=order_ctx,
                receipt_context=receipt_ctx,
            )
        )

    return AdminApprovalsListResponse(items=enriched, total=total)


@router.get(
    "/approvals/{code}/preview-discount",
    response_model=DiscountPreviewResponse,
    dependencies=[Depends(require_owner)],
)
async def preview_b2b_discount(
    code: str,
    session: SessionDep,
    pct: int = Query(..., ge=1, le=MAX_B2B_APPROVAL_DISCOUNT_PCT),
) -> DiscountPreviewResponse:
    norm_code = normalize_approval_code(code)
    if norm_code is None:
        raise HTTPException(status_code=400, detail="Mã yêu cầu duyệt phải có dạng AP-xxxx.")
    ticket = (
        await session.execute(
            select(Ticket).where(Ticket.code == norm_code, Ticket.kind == "approval").limit(1)
        )
    ).scalars().first()
    if ticket is None:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy yêu cầu duyệt {norm_code}.")
    if not ticket.order_code:
        draft_items = (ticket.payload or {}).get("draft_items")
        if not isinstance(draft_items, dict) or not draft_items:
            raise HTTPException(
                status_code=409,
                detail="Phiếu duyệt này chưa gắn với đơn hàng hoặc giỏ hàng báo giá.",
            )
        raw_basket = [
            {"sku": str(sku), "qty": int(qty)}
            for sku, qty in sorted(draft_items.items())
            if isinstance(sku, str) and type(qty) is int and qty > 0
        ]
        skus = sorted({it["sku"].strip().upper() for it in raw_basket if it["sku"].strip()})
        prod_rows = (
            await session.execute(
                select(Product).options(defer(Product.embedding)).where(Product.sku.in_(skus))
            )
        ).scalars().all()
        products_map = {
            str(p.sku).upper(): ProductLike(
                sku=p.sku,
                name=p.name,
                price=p.price,
                stock=p.stock,
                wholesale_min_qty=p.wholesale_min_qty if p.wholesale_min_qty is not None else 10,
                wholesale_discount_pct=(
                    p.wholesale_discount_pct if p.wholesale_discount_pct is not None else 5
                ),
            )
            for p in prod_rows
        }
        quote = compute_quote(products_map, raw_basket, approved_discount_pct=int(pct))
        return DiscountPreviewResponse(
            code=norm_code,
            order_code="Giỏ hàng chờ chốt",
            subtotal=int(quote["subtotal"]),
            discount_pct=int(pct),
            discount_vnd=int(quote["discount"]),
            total_vnd=int(quote["total"]),
        )
    order = (
        await session.execute(select(Order).where(Order.order_code == ticket.order_code).limit(1))
    ).scalars().first()
    if order is None:
        raise HTTPException(
            status_code=404, detail=f"Không tìm thấy đơn hàng {ticket.order_code}."
        )
    discount_vnd, total_vnd = compute_discounted_order_totals(int(order.subtotal), int(pct))
    return DiscountPreviewResponse(
        code=norm_code,
        order_code=str(order.order_code),
        subtotal=int(order.subtotal),
        discount_pct=int(pct),
        discount_vnd=discount_vnd,
        total_vnd=total_vnd,
    )


@router.post(
    "/approvals/{code}/approve",
    response_model=ApprovalDecisionResponse,
    dependencies=[Depends(require_owner)],
)
async def admin_approve_request(
    code: str,
    background_tasks: BackgroundTasks,
    req: ApprovalDecisionRequest | None = None,
) -> ApprovalDecisionResponse:
    return await _decide_approval(
        code=code, decision="approved", req=req, background_tasks=background_tasks
    )


@router.post(
    "/approvals/{code}/reject",
    response_model=ApprovalDecisionResponse,
    dependencies=[Depends(require_owner)],
)
async def admin_reject_request(
    code: str,
    background_tasks: BackgroundTasks,
    req: ApprovalDecisionRequest | None = None,
) -> ApprovalDecisionResponse:
    return await _decide_approval(
        code=code, decision="rejected", req=req, background_tasks=background_tasks
    )


# ───────────────────────────── Đơn hàng & Sổ phụ Thanh toán ─────────────────────────────


@router.get(
    "/orders",
    response_model=AdminOrdersListResponse,
    dependencies=[Depends(require_owner)],
)
async def admin_list_orders(
    session: SessionDep,
    payment_status: str | None = Query(default=None),
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=40, ge=1, le=100),
) -> AdminOrdersListResponse:
    filters: list[Any] = []
    if payment_status is not None and payment_status.strip():
        clean_ps = payment_status.strip().lower()
        if clean_ps not in {"pending", "paid", "review_required"}:
            raise HTTPException(status_code=400, detail="Trạng thái thanh toán không hợp lệ.")
        filters.append(Order.payment_status == clean_ps)

    clean_q = q.strip()
    if clean_q:
        pat = f"%{escape_ilike(clean_q)}%"
        filters.append(
            or_(
                Order.order_code.ilike(pat, escape="\\"),
                Order.shipping_address.ilike(pat, escape="\\"),
                Customer.name.ilike(pat, escape="\\"),
                Customer.phone.ilike(pat, escape="\\"),
            )
        )

    stmt = (
        select(Order, Customer)
        .outerjoin(Customer, Order.customer_id == Customer.id)
        .where(*filters)
        .order_by(Order.id.desc())
    )
    if isinstance(session, AsyncSession):
        count_stmt = (
            select(func.count(Order.id))
            .select_from(Order)
            .outerjoin(Customer, Order.customer_id == Customer.id)
            .where(*filters)
        )
        total = int((await session.execute(count_stmt)).scalar_one() or 0)
        sliced = list((await session.execute(stmt.limit(limit))).all())
    else:
        pairs = list((await session.execute(stmt)).all())
        total = len(pairs)
        sliced = pairs[:limit]

    order_codes = [str(ord_row.order_code) for ord_row, _ in sliced]
    receipts_by_order: dict[str, list[AdminReceiptRowOut]] = {}
    if order_codes:
        recs = (
            await session.execute(
                select(PaymentReceipt)
                .where(PaymentReceipt.order_code.in_(order_codes))
                .order_by(PaymentReceipt.id.desc())
            )
        ).scalars().all()
        for rec in recs:
            receipts_by_order.setdefault(str(rec.order_code), []).append(
                _serialize_receipt_row(rec)
            )

    items = [
        AdminOrderOut(
            order_code=str(ord_row.order_code),
            subtotal=int(ord_row.subtotal),
            discount=int(ord_row.discount),
            total=int(ord_row.total),
            payment_method=str(ord_row.payment_method),
            installment_months=ord_row.installment_months,
            payment_status=str(ord_row.payment_status),
            order_status=str(ord_row.order_status),
            shipping_address=str(ord_row.shipping_address or ""),
            customer_name=cust.name if cust else None,
            customer_phone=cust.phone if cust else None,
            customer_type=cust.customer_type if cust else None,
            items=list(ord_row.items or []),
            receipts=receipts_by_order.get(str(ord_row.order_code), []),
            created_at=ord_row.created_at.isoformat() if ord_row.created_at else None,
        )
        for ord_row, cust in sliced
    ]
    return AdminOrdersListResponse(items=items, total=total)


# ───────────────────────────── Tồn kho & Điều hướng GraphRAG ─────────────────────────────


@router.get(
    "/inventory",
    response_model=AdminInventoryListResponse,
    dependencies=[Depends(require_owner)],
)
async def admin_inventory(
    session: SessionDep,
    stock_filter: Literal["all", "alert", "out_of_stock", "low_stock"] = Query(default="all"),
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=60, ge=1, le=100),
) -> AdminInventoryListResponse:
    all_products = list(
        (
            await session.execute(
                select(Product)
                .options(defer(Product.embedding))
                .order_by(Product.stock.asc(), Product.sku.asc())
            )
        )
        .scalars()
        .all()
    )
    by_sku = {str(p.sku): p for p in all_products}

    replace_edges = list(
        (
            await session.execute(
                select(KBEdge).where(
                    KBEdge.src_type == "product",
                    KBEdge.dst_type == "product",
                    KBEdge.rel == "REPLACES",
                )
            )
        )
        .scalars()
        .all()
    )
    replacements_by_sku: dict[str, list[str]] = {}
    for edge in replace_edges:
        # Đồ thị khai báo `src REPLACES dst` (vd CHG-003 REPLACES CHG-002): liên kết hai chiều
        # để khi sản phẩm `dst` hết hàng sẽ hiện sản phẩm `src` thay thế còn kho.
        replacements_by_sku.setdefault(str(edge.dst_id), []).append(str(edge.src_id))
        replacements_by_sku.setdefault(str(edge.src_id), []).append(str(edge.dst_id))

    out_of_stock_count = sum(1 for p in all_products if int(p.stock) <= 0)
    low_stock_count = sum(1 for p in all_products if 0 < int(p.stock) <= LOW_STOCK_THRESHOLD)

    clean_q = q.strip().lower()
    filtered: list[Product] = []
    for p in all_products:
        stock = int(p.stock)
        if stock_filter == "out_of_stock" and stock > 0:
            continue
        if stock_filter == "low_stock" and not (0 < stock <= LOW_STOCK_THRESHOLD):
            continue
        if stock_filter == "alert" and stock > LOW_STOCK_THRESHOLD:
            continue
        if clean_q:
            haystack = f"{p.sku} {p.name} {p.category} {p.brand}".lower()
            if clean_q not in haystack:
                continue
        filtered.append(p)

    items: list[AdminInventoryItemOut] = []
    for p in filtered[:limit]:
        seen: set[str] = {str(p.sku)}
        hints: list[AdminReplacementHint] = []
        for rep_sku in replacements_by_sku.get(str(p.sku), []):
            if rep_sku in seen:
                continue
            seen.add(rep_sku)
            rep = by_sku.get(rep_sku)
            if rep is not None and int(rep.stock) > 0:
                hints.append(
                    AdminReplacementHint(
                        sku=str(rep.sku),
                        name=str(rep.name),
                        price=int(rep.price),
                        stock=int(rep.stock),
                    )
                )
        items.append(
            AdminInventoryItemOut(
                sku=str(p.sku),
                name=str(p.name),
                category=str(p.category),
                brand=str(p.brand),
                price=int(p.price),
                stock=int(p.stock),
                warranty_months=int(p.warranty_months),
                replacements=hints,
            )
        )

    return AdminInventoryListResponse(
        items=items,
        total=len(filtered),
        out_of_stock_count=out_of_stock_count,
        low_stock_count=low_stock_count,
    )


# ───────────────────────────── Phiếu Bảo hành BH-xxxx ─────────────────────────────


def _serialize_warranty_ticket(ticket: Ticket) -> AdminWarrantyTicketOut:
    payload = dict(ticket.payload or {})
    return AdminWarrantyTicketOut(
        code=str(ticket.code),
        order_code=ticket.order_code,
        status=str(ticket.status),
        priority=str(ticket.priority),
        summary=str(ticket.summary),
        sku=str(payload["sku"]) if payload.get("sku") else None,
        customer_phone=str(payload["customer_phone"]) if payload.get("customer_phone") else None,
        comments=list(ticket.comments or []),
        created_at=_iso_or_now(ticket.created_at),
    )


@router.get(
    "/tickets",
    response_model=AdminWarrantyTicketsResponse,
    dependencies=[Depends(require_owner)],
)
async def admin_list_warranty_tickets(
    session: SessionDep,
    status: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
) -> AdminWarrantyTicketsResponse:
    filters: list[Any] = [Ticket.kind == "warranty"]
    if status is not None and status.strip():
        norm = status.strip().lower()
        if norm not in VALID_WARRANTY_STATUSES:
            raise HTTPException(status_code=400, detail="Trạng thái phiếu bảo hành không hợp lệ.")
        filters.append(Ticket.status == norm)

    total = int((await session.execute(select(func.count(Ticket.id)).where(*filters))).scalar_one())
    rows = list(
        (
            await session.execute(
                select(Ticket).where(*filters).order_by(Ticket.id.desc()).limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return AdminWarrantyTicketsResponse(
        items=[_serialize_warranty_ticket(t) for t in rows],
        total=total,
    )


@router.patch(
    "/tickets/{code}",
    response_model=AdminWarrantyTicketOut,
    dependencies=[Depends(require_owner)],
)
async def admin_update_warranty_ticket(
    code: str,
    req: WarrantyTicketUpdateRequest,
    session: SessionDep,
) -> AdminWarrantyTicketOut:
    norm_code = normalize_ticket_code(code)
    if norm_code is None:
        raise HTTPException(status_code=400, detail="Mã phiếu bảo hành phải có dạng BH-xxxx.")

    async with session.begin():
        ticket = (
            await session.execute(
                select(Ticket)
                .where(Ticket.code == norm_code, Ticket.kind == "warranty")
                .with_for_update()
            )
        ).scalars().first()
        if ticket is None:
            raise HTTPException(status_code=404, detail=f"Không tìm thấy phiếu {norm_code}.")
        ticket.status = req.status
        note = req.owner_note.strip() if req.owner_note and req.owner_note.strip() else None
        if note:
            ticket.comments = [
                *list(ticket.comments or []),
                {
                    "text": f"[Chủ shop · {req.status}] {note}",
                    "created_at": datetime.now(UTC).isoformat(),
                },
            ]
        await session.flush()

    return _serialize_warranty_ticket(ticket)


# ───────────────────────────── X-Ray AI Trace & 5 Khiên Guardrails ─────────────────────────────


@router.get(
    "/traces",
    response_model=AdminTracesResponse,
    dependencies=[Depends(require_owner)],
)
async def admin_list_traces(
    session: SessionDep,
    only_flagged: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=50),
) -> AdminTracesResponse:
    sess_stmt = select(ChatSession, Customer).outerjoin(
        Customer, ChatSession.customer_id == Customer.id
    )
    if only_flagged and isinstance(session, AsyncSession):
        flagged_msg = exists(
            select(literal_column("1")).where(
                ChatMessage.session_id == ChatSession.id,
                ChatMessage.role == "assistant",
                or_(
                    ChatMessage.trace["guardrail"]["passed"].astext == "false",
                    ChatMessage.trace["guardrail"]["retried"].astext == "true",
                    func.jsonb_array_length(
                        func.coalesce(ChatMessage.trace["tools"], literal_column("'[]'::jsonb"))
                    )
                    > 0,
                ),
            )
        )
        sess_stmt = sess_stmt.where(flagged_msg)

    rows = list(
        (
            await session.execute(
                sess_stmt.order_by(ChatSession.updated_at.desc()).limit(limit)
            )
        ).all()
    )
    session_ids = [str(s.id) for s, _ in rows]
    msgs_by_session: dict[str, list[ChatMessage]] = {}
    if session_ids:
        if isinstance(session, AsyncSession):
            ranked = (
                select(
                    ChatMessage.id.label("msg_id"),
                    func.row_number()
                    .over(
                        partition_by=ChatMessage.session_id,
                        order_by=ChatMessage.id.desc(),
                    )
                    .label("rn"),
                )
                .where(ChatMessage.session_id.in_(session_ids))
                .subquery()
            )
            msg_stmt = (
                select(ChatMessage)
                .join(ranked, ChatMessage.id == ranked.c.msg_id)
                .where(ranked.c.rn <= 60)
                .order_by(ChatMessage.id.asc())
            )
        else:
            msg_stmt = (
                select(ChatMessage)
                .where(ChatMessage.session_id.in_(session_ids))
                .order_by(ChatMessage.id.asc())
            )
        all_msgs = (await session.execute(msg_stmt)).scalars().all()
        for m in all_msgs:
            msgs_by_session.setdefault(str(m.session_id), []).append(m)

    out_sessions: list[AdminTraceSessionOut] = []
    for chat_sess, cust in rows:
        raw_msgs = msgs_by_session.get(str(chat_sess.id), [])
        turns: list[AdminTraceTurnOut] = []
        tool_calls_total = 0
        retried_total = 0
        blocked_total = 0

        pending_user: dict[str, Any] | None = None
        for msg in raw_msgs:
            ser = serialize_chat_message(msg)
            raw_trace = msg.trace if isinstance(msg.trace, dict) else {}
            if ser["role"] == "user":
                pending_user = {**ser, "turn_id": raw_trace.get("turn_id")}
                continue
            tools = list(ser["tools"] or [])
            guard = ser["guardrail"]
            tool_calls_total += len(tools)
            if isinstance(guard, dict):
                if not guard.get("passed", True):
                    blocked_total += 1
                elif guard.get("retried"):
                    retried_total += 1
            turn_item = AdminTraceTurnOut(
                turn_id=str(raw_trace.get("turn_id") or (pending_user or {}).get("turn_id") or "")
                or None,
                user_text=str((pending_user or {}).get("text") or ""),
                image_ref=(pending_user or {}).get("image_ref"),
                image_url=(pending_user or {}).get("image_url"),
                assistant_text=str(ser["text"]),
                tools=tools,
                guardrail=guard,
                artifacts=list(ser["artifacts"] or []),
                latency_ms=ser["latency_ms"],
                created_at=str(ser["created_at"]),
            )
            turns.append(turn_item)
            pending_user = None

        if only_flagged and retried_total == 0 and blocked_total == 0 and tool_calls_total == 0:
            continue

        out_sessions.append(
            AdminTraceSessionOut(
                session_id=str(chat_sess.id),
                customer_name=cust.name if cust else None,
                customer_phone=cust.phone if cust else None,
                stage=str(chat_sess.stage or "consult"),
                slots=dict(chat_sess.slots or {}),
                turn_count=len(turns),
                tool_call_count=tool_calls_total,
                retried_count=retried_total,
                blocked_count=blocked_total,
                updated_at=_iso_or_now(chat_sess.updated_at),
                turns=list(reversed(turns)),
            )
        )

    return AdminTracesResponse(items=out_sessions, total=len(out_sessions))


# ───────────────────────────── Trợ lý số liệu cho Chủ shop ─────────────────────────────


@router.post(
    "/assistant",
    response_model=AdminAssistantResponse,
    dependencies=[Depends(require_owner)],
)
async def admin_assistant(
    req: AdminAssistantRequest, session: SessionDep
) -> AdminAssistantResponse:
    """Chủ shop hỏi bằng tiếng Việt; số liệu luôn được tính tại Backend từ orders/products."""
    now = datetime.now(UTC)
    query = parse_admin_question(req.question, now=now)
    windows = order_windows(query, now)
    orders = []
    if windows:
        columns = [Order.created_at, Order.payment_status, Order.order_status]
        if query.intent in {"revenue", "overview"}:
            columns.extend([Order.total, Order.discount])
        if query.intent != "revenue":
            columns.append(Order.items)
        period_filters = [
            and_(Order.created_at >= start, Order.created_at < end) for start, end in windows
        ]
        stmt = select(Order).options(load_only(*columns)).where(
            Order.payment_status == "paid",
            Order.order_status.not_in(sorted(EXCLUDED_ORDER_STATUSES)),
            or_(*period_filters),
        )
        orders = list((await session.execute(stmt)).scalars().all())
    products = []
    if needs_stock(query):
        stock = select(Product).options(load_only(Product.sku, Product.name, Product.stock,
                                                  Product.price))
        if query.sku:
            stock = stock.where(Product.sku == query.sku)
        products = list((await session.execute(stock)).scalars().all())
    result = answer_query(query, orders, products, now)
    return AdminAssistantResponse(
        intent=result.intent,
        question=req.question.strip(),
        answer=result.answer,
        period=result.period,
        period_label=result.period_label,
        metrics=result.metrics,
        table=result.table,
        series=result.series,
        suggestions=result.suggestions,
    )
