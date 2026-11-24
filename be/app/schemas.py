from typing import Any

from pydantic import BaseModel, Field, field_validator


class ChatRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=128)
    message: str = Field(..., min_length=1, max_length=4000)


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


class ApprovalsListResponse(BaseModel):
    items: list[ApprovalItemOut]
    total: int


class ApprovalDecisionResponse(BaseModel):
    ok: bool
    approval: ApprovalItemOut
    order_updated: bool
    message: str
