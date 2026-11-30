from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import defer

from app.db import ReadSessionLocal
from app.models import Product
from app.rag.retrieve import escape_ilike
from app.rag.sku import normalize_product_sku
from app.schemas import (
    CompatDeviceOut,
    CompatibilityResponse,
    CompatItemOut,
    ProductItemOut,
    ProductsListResponse,
)
from app.services.compat_core import DEVICES, check_product, device_from_text

router = APIRouter(prefix="/api", tags=["products"])


@router.get("/products", response_model=ProductsListResponse)
async def list_products(
    q: str = Query(default="", description="Từ khóa tìm kiếm sản phẩm"),
    limit: int = Query(default=10, ge=1, le=50),
) -> ProductsListResponse:
    q_clean = q.strip()
    exact_sku = normalize_product_sku(q_clean)
    async with ReadSessionLocal() as session:
        stmt = select(Product).options(defer(Product.embedding))
        if exact_sku:
            stmt = stmt.where(Product.sku == exact_sku)
        elif q_clean:
            pat = f"%{escape_ilike(q_clean)}%"
            stmt = stmt.where(
                or_(
                    Product.sku.ilike(pat, escape="\\"),
                    Product.name.ilike(pat, escape="\\"),
                    Product.category.ilike(pat, escape="\\"),
                    Product.brand.ilike(pat, escape="\\"),
                    Product.description.ilike(pat, escape="\\"),
                )
            )
        stmt = stmt.order_by(Product.sku).limit(limit)
        rows = list((await session.execute(stmt)).scalars().all())

    items = [
        ProductItemOut(
            sku=row.sku,
            name=row.name,
            category=row.category,
            brand=row.brand,
            price=row.price,
            stock=row.stock,
            warranty_months=row.warranty_months,
            description=row.description,
            specs=row.specs,
            image_url=row.image_url,
            wholesale_min_qty=row.wholesale_min_qty,
            wholesale_discount_pct=row.wholesale_discount_pct,
        )
        for row in rows
    ]
    return ProductsListResponse(items=items, total=len(items))


@router.get("/products/compatibility", response_model=CompatibilityResponse)
async def products_compatibility(
    device: str = Query(default="", max_length=32, description="Khóa máy, vd `macbook`"),
    device_text: str = Query(
        default="", max_length=255, description="Tên máy tự do trong hồ sơ, vd `MacBook Air M2`"
    ),
) -> CompatibilityResponse:
    key = device.strip() or device_from_text(device_text) or ""
    target = DEVICES.get(key)
    if target is None:
        raise HTTPException(status_code=422, detail="Chưa hỗ trợ loại máy này.")
    async with ReadSessionLocal() as session:
        rows = (
            await session.execute(select(Product.sku, Product.specs).order_by(Product.sku))
        ).all()
    return CompatibilityResponse(
        device=CompatDeviceOut(key=target.key, label=target.label),
        devices=[CompatDeviceOut(key=d.key, label=d.label) for d in DEVICES.values()],
        items=[
            CompatItemOut(**check_product(specs, target).as_dict(sku)) for sku, specs in rows
        ],
    )
