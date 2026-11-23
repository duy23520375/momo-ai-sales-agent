from fastapi import APIRouter, Query
from sqlalchemy import or_, select

from app.db import SessionLocal
from app.models import Product
from app.schemas import ProductItemOut, ProductsListResponse

router = APIRouter(prefix="/api", tags=["products"])


@router.get("/products", response_model=ProductsListResponse)
async def list_products(
    q: str = Query(default="", description="Từ khóa tìm kiếm sản phẩm"),
    limit: int = Query(default=10, ge=1, le=50),
) -> ProductsListResponse:
    q_clean = q.strip()
    async with SessionLocal() as session:
        stmt = select(Product)
        if q_clean:
            pat = f"%{q_clean}%"
            stmt = stmt.where(
                or_(
                    Product.sku.ilike(pat),
                    Product.name.ilike(pat),
                    Product.category.ilike(pat),
                    Product.brand.ilike(pat),
                    Product.description.ilike(pat),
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
        )
        for row in rows
    ]
    return ProductsListResponse(items=items, total=len(items))
