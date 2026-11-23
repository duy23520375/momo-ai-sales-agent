from typing import Any

from pydantic import BaseModel, Field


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
