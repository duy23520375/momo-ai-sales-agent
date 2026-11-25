from collections import defaultdict
from typing import Any

from sqlalchemy import cast, or_, select
from sqlalchemy.dialects.postgresql import TEXT
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import FAQ, KBEdge, Product
from app.rag.embedder_client import embed


def _serialize_product(
    product: Product,
    related: list[dict[str, str]] | None = None,
    faq_ids: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "sku": product.sku,
        "name": product.name,
        "category": product.category,
        "brand": product.brand,
        "price": product.price,
        "stock": product.stock,
        "warranty_months": product.warranty_months,
        "description": product.description,
        "specs": product.specs,
        "image_url": product.image_url,
        "related": related or [],
        "faq_ids": faq_ids or [],
    }


async def search_products(
    session: AsyncSession,
    query: str,
    category: str | None = None,
    max_price: int | None = None,
    k: int = 5,
) -> list[dict[str, Any]]:
    filters = []
    if category and category.strip():
        filters.append(Product.category.ilike(f"%{category.strip()}%"))
    if max_price is not None:
        filters.append(Product.price <= max_price)

    vector_hits: list[Product] = []
    if query.strip():
        try:
            q_vec = (await embed([query.strip()], kind="query"))[0]
            stmt = (
                select(Product)
                .where(Product.embedding.is_not(None), *filters)
                .order_by(Product.embedding.cosine_distance(q_vec))
                .limit(k)
            )
            vector_hits = list((await session.execute(stmt)).scalars().all())
        except Exception:
            vector_hits = []

    keyword_hits: list[Product] = []
    q_clean = query.strip()
    if q_clean:
        tokens = [t for t in q_clean.split() if len(t) >= 2]
        terms = [q_clean] + tokens[:4]
        kw_clauses = []
        for term in terms:
            pat = f"%{term}%"
            kw_clauses.extend(
                [
                    Product.sku.ilike(pat),
                    Product.name.ilike(pat),
                    Product.category.ilike(pat),
                    Product.brand.ilike(pat),
                    Product.description.ilike(pat),
                    cast(Product.specs, TEXT).ilike(pat),
                ]
            )
        kw_stmt = select(Product).where(*filters, or_(*kw_clauses)).limit(k)
        keyword_hits = list((await session.execute(kw_stmt)).scalars().all())
    elif not vector_hits:
        kw_stmt = select(Product).where(*filters).order_by(Product.sku).limit(k)
        keyword_hits = list((await session.execute(kw_stmt)).scalars().all())

    merged: list[Product] = []
    seen_skus: set[str] = set()
    for p in [*vector_hits, *keyword_hits]:
        if p.sku not in seen_skus:
            seen_skus.add(p.sku)
            merged.append(p)
        if len(merged) >= k:
            break

    if not merged:
        return []

    merged.sort(
        key=lambda p: (
            0 if q_clean and p.sku.lower() == q_clean.lower() else (1 if p.stock > 0 else 2)
        )
    )

    hit_skus = [p.sku for p in merged]
    edge_stmt = select(KBEdge).where(KBEdge.src_type == "product", KBEdge.src_id.in_(hit_skus))
    edges = list((await session.execute(edge_stmt)).scalars().all())

    related_skus: set[str] = set()
    seen_rel_dsts: dict[str, set[str]] = defaultdict(set)
    rel_prod_map: dict[str, list[tuple[str, str]]] = defaultdict(list)
    rel_faq_map: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        if edge.dst_type == "product" and edge.dst_id not in seen_rel_dsts[edge.src_id]:
            seen_rel_dsts[edge.src_id].add(edge.dst_id)
            rel_prod_map[edge.src_id].append((edge.dst_id, edge.rel))
            related_skus.add(edge.dst_id)
        elif edge.dst_type == "faq" and edge.dst_id not in rel_faq_map[edge.src_id]:
            rel_faq_map[edge.src_id].append(edge.dst_id)

    related_names: dict[str, str] = {}
    if related_skus:
        rel_rows = (
            await session.execute(
                select(Product.sku, Product.name).where(Product.sku.in_(related_skus))
            )
        ).all()
        related_names = {sku: name for sku, name in rel_rows}

    results: list[dict[str, Any]] = []
    for p in merged:
        rel_items = [
            {"sku": dst_sku, "name": related_names[dst_sku], "rel": rel}
            for dst_sku, rel in rel_prod_map.get(p.sku, [])
            if dst_sku in related_names
        ]
        results.append(
            _serialize_product(p, related=rel_items, faq_ids=rel_faq_map.get(p.sku, []))
        )
    return results


async def search_faqs(session: AsyncSession, query: str, k: int = 3) -> list[dict[str, Any]]:
    q_clean = query.strip()
    vector_hits: list[FAQ] = []
    if q_clean:
        try:
            q_vec = (await embed([q_clean], kind="query"))[0]
            stmt = (
                select(FAQ)
                .where(FAQ.embedding.is_not(None))
                .order_by(FAQ.embedding.cosine_distance(q_vec))
                .limit(k)
            )
            vector_hits = list((await session.execute(stmt)).scalars().all())
        except Exception:
            vector_hits = []

    if len(vector_hits) < k:
        if q_clean:
            tokens = [t for t in q_clean.split() if len(t) >= 2]
            terms = [q_clean] + tokens[:4]
            clauses = []
            for term in terms:
                pat = f"%{term}%"
                clauses.extend([FAQ.question.ilike(pat), FAQ.answer.ilike(pat)])
            kw_stmt = select(FAQ).where(or_(*clauses)).limit(k)
        else:
            kw_stmt = select(FAQ).limit(k)
        kw_hits = list((await session.execute(kw_stmt)).scalars().all())
        seen_ids = {f.id for f in vector_hits}
        for f in kw_hits:
            if f.id not in seen_ids:
                seen_ids.add(f.id)
                vector_hits.append(f)
            if len(vector_hits) >= k:
                break

    return [
        {"id": f.id, "topic": f.topic, "question": f.question, "answer": f.answer}
        for f in vector_hits[:k]
    ]
