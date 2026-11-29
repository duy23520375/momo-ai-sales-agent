"""Pydantic schemas cho nhóm endpoint quản trị Chủ shop (/api/admin/*)."""

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas import ApprovalItemOut, GuardrailOut, ToolChipOut


class OwnerOut(BaseModel):
    username: str
    name: str
    auth_mode: str = "password"


class OwnerAuthConfigResponse(BaseModel):
    demo_login_enabled: bool
    owner_name: str
    owner_username_hint: str | None = None


class OwnerLoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=256)


class OwnerAuthResponse(BaseModel):
    token: str
    owner: OwnerOut


class AdminSystemStatus(BaseModel):
    llm_mode: str
    allow_payment_simulation: bool
    webhook_configured: bool


class AdminOverviewResponse(BaseModel):
    pending_approvals_count: int
    pending_b2b_count: int
    pending_receipt_count: int
    pending_refund_count: int
    unmatched_transfers_count: int
    orders_total_count: int
    paid_orders_count: int
    pending_orders_count: int
    review_required_orders_count: int
    paid_revenue_vnd: int
    pending_revenue_vnd: int
    products_total_count: int
    out_of_stock_count: int
    low_stock_count: int
    open_warranty_count: int
    sessions_total_count: int
    turns_total_count: int
    guardrail_passed_count: int
    guardrail_retried_count: int
    guardrail_blocked_count: int
    avg_latency_ms: int
    system: AdminSystemStatus


class AdminReceiptRowOut(BaseModel):
    tx_ref: str
    order_code: str
    amount: int
    content: str
    risk_status: str
    risk_reason: str
    created_at: str | None = None


class AdminApprovalOrderContext(BaseModel):
    order_code: str
    subtotal: int
    discount: int
    total: int
    payment_method: str
    installment_months: int | None = None
    payment_status: str
    order_status: str
    customer_name: str | None = None
    customer_phone: str | None = None
    customer_type: str | None = None
    items: list[dict[str, Any]] = Field(default_factory=list)
    created_at: str | None = None
    preview_discount_vnd: int | None = None
    preview_total_vnd: int | None = None


class AdminApprovalReceiptContext(BaseModel):
    image_ref: str | None = None
    image_url: str | None = None
    receipt_risk: str | None = None
    risk_reason: str | None = None
    tx_ref: str | None = None
    extracted: dict[str, Any] | None = None
    ledger_rows: list[AdminReceiptRowOut] = Field(default_factory=list)


class AdminApprovalItemOut(ApprovalItemOut):
    order_context: AdminApprovalOrderContext | None = None
    receipt_context: AdminApprovalReceiptContext | None = None


class AdminApprovalsListResponse(BaseModel):
    items: list[AdminApprovalItemOut]
    total: int


class DiscountPreviewResponse(BaseModel):
    code: str
    order_code: str
    subtotal: int
    discount_pct: int
    discount_vnd: int
    total_vnd: int


class AdminOrderOut(BaseModel):
    order_code: str
    subtotal: int
    discount: int
    total: int
    payment_method: str
    installment_months: int | None = None
    payment_status: str
    order_status: str
    shipping_address: str
    customer_name: str | None = None
    customer_phone: str | None = None
    customer_type: str | None = None
    items: list[dict[str, Any]] = Field(default_factory=list)
    receipts: list[AdminReceiptRowOut] = Field(default_factory=list)
    created_at: str | None = None


class AdminOrdersListResponse(BaseModel):
    items: list[AdminOrderOut]
    total: int


class AdminReplacementHint(BaseModel):
    sku: str
    name: str
    price: int
    stock: int


class AdminInventoryItemOut(BaseModel):
    sku: str
    name: str
    category: str
    brand: str
    price: int
    stock: int
    warranty_months: int
    replacements: list[AdminReplacementHint] = Field(default_factory=list)


class AdminInventoryListResponse(BaseModel):
    items: list[AdminInventoryItemOut]
    total: int
    out_of_stock_count: int
    low_stock_count: int


class AdminWarrantyTicketOut(BaseModel):
    code: str
    order_code: str | None = None
    status: str
    priority: str
    summary: str
    sku: str | None = None
    customer_phone: str | None = None
    comments: list[dict[str, Any]] = Field(default_factory=list)
    created_at: str


class AdminWarrantyTicketsResponse(BaseModel):
    items: list[AdminWarrantyTicketOut]
    total: int


class WarrantyTicketUpdateRequest(BaseModel):
    status: Literal["open", "in_progress", "resolved", "closed"]
    owner_note: str | None = Field(default=None, max_length=1000)


class AdminTraceTurnOut(BaseModel):
    turn_id: str | None = None
    user_text: str
    image_ref: str | None = None
    image_url: str | None = None
    assistant_text: str
    tools: list[ToolChipOut] = Field(default_factory=list)
    guardrail: GuardrailOut | None = None
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    latency_ms: int | None = None
    created_at: str


class AdminTraceSessionOut(BaseModel):
    session_id: str
    customer_name: str | None = None
    customer_phone: str | None = None
    stage: str
    slots: dict[str, Any] = Field(default_factory=dict)
    turn_count: int
    tool_call_count: int
    retried_count: int
    blocked_count: int
    updated_at: str
    turns: list[AdminTraceTurnOut] = Field(default_factory=list)


class AdminTracesResponse(BaseModel):
    items: list[AdminTraceSessionOut]
    total: int


class AdminAssistantRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=500)


class AdminAssistantMetric(BaseModel):
    label: str
    value: int
    unit: Literal["vnd", "count"]
    change_pct: float | None = None


class AdminAssistantTable(BaseModel):
    columns: list[str]
    rows: list[list[str | int]]


class AdminAssistantPoint(BaseModel):
    label: str
    value: int


class AdminAssistantResponse(BaseModel):
    intent: Literal["revenue", "top_selling", "overstock", "low_stock", "overview", "help"]
    question: str
    answer: str
    period: Literal["day", "week", "month", "quarter", "year"] | None = None
    period_label: str | None = None
    metrics: list[AdminAssistantMetric] = Field(default_factory=list)
    table: AdminAssistantTable | None = None
    series: list[AdminAssistantPoint] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
