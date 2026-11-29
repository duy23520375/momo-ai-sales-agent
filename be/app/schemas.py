from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class UploadImageResponse(BaseModel):
    ok: bool = True
    image_ref: str
    mime_type: str
    size_bytes: int
    url: str


class ChatRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=128)
    message: str = Field(default="", max_length=4000)
    image_ref: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def _require_message_or_image(self) -> "ChatRequest":
        if not self.message.strip() and not (self.image_ref and self.image_ref.strip()):
            raise ValueError("Cần nhập nội dung tin nhắn hoặc đính kèm ảnh.")
        return self


class ProductItemOut(BaseModel):
    sku: str
    name: str
    category: str
    brand: str
    price: int
    stock: int
    warranty_months: int
    description: str
    specs: dict[str, Any]
    image_url: str | None = None
    wholesale_min_qty: int = 10
    wholesale_discount_pct: int = 5


class CompatDeviceOut(BaseModel):
    key: str
    label: str


class CompatItemOut(BaseModel):
    sku: str
    status: Literal["ok", "warn", "no", "neutral"]
    reason: str
    suggest_sku: str | None = None


class CompatibilityResponse(BaseModel):
    device: CompatDeviceOut
    devices: list[CompatDeviceOut]
    items: list[CompatItemOut]


class ProductsListResponse(BaseModel):
    items: list[ProductItemOut]
    total: int


class HealthResponse(BaseModel):
    status: str
    db: str
    embedder: str
    llm_mode: str


class ApprovalDecisionRequest(BaseModel):
    reviewer_note: str | None = Field(default=None, max_length=1000)
    approved_discount_pct: int | None = Field(default=None, ge=1, le=50)
    # Required when approving an unmatched bank transfer: the order (DH-xxxx) to settle with it.
    assign_order_code: str | None = Field(default=None, max_length=32)

    @field_validator("approved_discount_pct", mode="before")
    @classmethod
    def _reject_bool_discount(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("approved_discount_pct must be an integer percentage")
        return value


class ApprovalItemOut(BaseModel):
    id: int
    code: str
    approval_kind: str
    order_code: str | None = None
    status: str
    priority: str
    summary: str
    requested_discount_pct: int | None = None
    approved_discount_pct: int | None = None
    reviewer_note: str | None = None
    reviewed_at: str | None = None
    comments: list[dict[str, Any]]
    created_at: str
    # Unmatched bank transfer awaiting manual assignment (tx_ref, amount, content, received_at).
    transfer: dict[str, Any] | None = None
    # Unmatched transfers with the same amount, attached to a customer's payment claim.
    candidate_transfers: list[dict[str, Any]] = Field(default_factory=list)
    # Pending bank-transfer orders with the same amount, suggested for an unmatched transfer.
    candidate_orders: list[dict[str, Any]] = Field(default_factory=list)


class ApprovalsListResponse(BaseModel):
    items: list[ApprovalItemOut]
    total: int


class ApprovalDecisionResponse(BaseModel):
    ok: bool
    approval: ApprovalItemOut
    order_updated: bool
    message: str
    # Number of customer chats that received the bot's proactive follow-up message.
    customer_notified_sessions: int = 0


class ApprovalDecidedWebhookRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=32)
    decision: Literal["approved", "rejected"] | None = None
    approved_discount_pct: int | None = Field(default=None, ge=1, le=50)
    reviewer_note: str | None = Field(default=None, max_length=1000)
    assign_order_code: str | None = Field(default=None, max_length=32)

    @field_validator("approved_discount_pct", mode="before")
    @classmethod
    def _reject_bool_webhook_discount(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("approved_discount_pct must be an integer percentage")
        return value


class ApprovalDecidedWebhookResponse(BaseModel):
    ok: bool
    code: str
    status: str
    order_updated: bool = False
    already_notified: bool
    notified_sessions: int


class ToolChipOut(BaseModel):
    name: str
    status: str
    summary: str | None = None


class GuardrailOut(BaseModel):
    passed: bool
    violations: list[str] = Field(default_factory=list)
    retried: bool = False


class ChatHistoryMessageOut(BaseModel):
    id: str
    role: str
    text: str
    image_ref: str | None = None
    image_url: str | None = None
    tools: list[ToolChipOut] = Field(default_factory=list)
    guardrail: GuardrailOut | None = None
    artifacts: list[dict[str, Any]] = Field(default_factory=list)
    latency_ms: int | None = None
    created_at: str
    # True for a message the bot sent on its own (e.g. after the owner decided an AP-xxxx).
    proactive: bool = False


class ChatSessionHistoryResponse(BaseModel):
    session_id: str
    exists: bool
    stage: str
    slots: dict[str, Any] = Field(default_factory=dict)
    messages: list[ChatHistoryMessageOut] = Field(default_factory=list)


class SepayWebhookRequest(BaseModel):
    id: int | str | None = None
    gateway: str | None = None
    transactionDate: str | None = None
    accountNumber: str | None = None
    code: str | None = None
    content: str = ""
    transferType: str = "in"
    transferAmount: int
    accumulated: int | None = None
    subAccount: str | None = None
    referenceCode: str | None = None
    description: str | None = None

    @field_validator("transferAmount", mode="before")
    @classmethod
    def _reject_bool_amount(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("transferAmount must be an integer")
        return value

    @field_validator("id", mode="before")
    @classmethod
    def _reject_bool_id(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("id cannot be boolean")
        return value


class SimulatePaymentRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=128)
    amount: int | None = Field(default=None, gt=0)
    content: str | None = Field(default=None, max_length=500)

    @field_validator("amount", mode="before")
    @classmethod
    def _reject_bool_sim_amount(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("amount must be an integer")
        return value


class PaymentWebhookResponse(BaseModel):
    ok: bool = True
    ignored: bool = False
    duplicate: bool = False
    tx_ref: str = ""
    order_code: str | None = None
    order_updated: bool = False
    payment_status: str | None = None
    order_status: str | None = None
    risk_status: str = ""
    approval_code: str | None = None
    message: str = ""


class OrderPaymentStatusResponse(BaseModel):
    order_code: str
    order_status: str
    payment_status: str
    payment_method: str
    total: int
    discount: int
    allow_simulation: bool = False


class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    phone: str = Field(..., min_length=9, max_length=20)
    password: str = Field(..., min_length=1, max_length=256)
    email: str | None = Field(default=None, max_length=255)
    address: str | None = Field(default=None, max_length=500)


class LoginRequest(BaseModel):
    phone: str = Field(..., min_length=1, max_length=20)
    password: str = Field(..., min_length=1, max_length=256)


class ProfileUpdateRequest(BaseModel):
    """Chỉ cập nhật trường được gửi lên; chuỗi rỗng = xóa trường tùy chọn."""

    name: str | None = Field(default=None, max_length=120)
    email: str | None = Field(default=None, max_length=255)
    address: str | None = Field(default=None, max_length=500)
    customer_type: str | None = Field(default=None, max_length=32)
    company: str | None = Field(default=None, max_length=255)
    tax_id: str | None = Field(default=None, max_length=32)
    device: str | None = Field(default=None, max_length=255)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=256)
    new_password: str = Field(..., min_length=1, max_length=256)


class CustomerOut(BaseModel):
    id: int
    name: str
    phone: str
    email: str | None = None
    customer_type: str
    address: str | None = None
    company: str | None = None
    tax_id: str | None = None
    device: str | None = None
    created_at: str | None = None


class AuthResponse(BaseModel):
    token: str
    customer: CustomerOut


class CustomerOrderOut(BaseModel):
    order_code: str
    items: list[dict[str, Any]]
    subtotal: int
    discount: int
    total: int
    payment_method: str
    installment_months: int | None = None
    payment_status: str
    order_status: str
    shipping_address: str
    created_at: str | None = None


class CustomerOrdersResponse(BaseModel):
    items: list[CustomerOrderOut]
