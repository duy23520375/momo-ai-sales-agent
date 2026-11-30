import unicodedata
from collections import defaultdict
from typing import Any

from sqlalchemy import cast, or_, select
from sqlalchemy.dialects.postgresql import TEXT
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.models import FAQ, KBEdge, Product
from app.rag.embedder_client import embed
from app.rag.sku import normalize_product_sku

_RRF_K = 60

_CATEGORY_ALIASES: dict[str, str] = {
    "keyboard": "Bàn phím cơ",
    "keyboards": "Bàn phím cơ",
    "mechanical keyboard": "Bàn phím cơ",
    "ban phim": "Bàn phím cơ",
    "ban phim co": "Bàn phím cơ",
    "mouse": "Chuột máy tính",
    "mice": "Chuột máy tính",
    "chuot": "Chuột máy tính",
    "chuot may tinh": "Chuột máy tính",
    "hub": "Hub & Cáp chuyển",
    "usb hub": "Hub & Cáp chuyển",
    "dock": "Hub & Cáp chuyển",
    "cable": "Hub & Cáp chuyển",
    "adapter": "Hub & Cáp chuyển",
    "cap": "Hub & Cáp chuyển",
    "hub & cap chuyen": "Hub & Cáp chuyển",
    "charger": "Sạc & Nguồn",
    "chargers": "Sạc & Nguồn",
    "power": "Sạc & Nguồn",
    "gan": "Sạc & Nguồn",
    "sac": "Sạc & Nguồn",
    "cu sac": "Sạc & Nguồn",
    "sac & nguon": "Sạc & Nguồn",
    "headphone": "Tai nghe",
    "headphones": "Tai nghe",
    "headset": "Tai nghe",
    "earphone": "Tai nghe",
    "audio": "Tai nghe",
    "tai nghe": "Tai nghe",
    "stand": "Giá đỡ & Arm màn hình",
    "arm": "Giá đỡ & Arm màn hình",
    "monitor arm": "Giá đỡ & Arm màn hình",
    "mount": "Giá đỡ & Arm màn hình",
    "gia do": "Giá đỡ & Arm màn hình",
    "tay nang": "Giá đỡ & Arm màn hình",
    "webcam": "Webcam & Micro",
    "camera": "Webcam & Micro",
    "mic": "Webcam & Micro",
    "microphone": "Webcam & Micro",
    "webcam & micro": "Webcam & Micro",
    "lamp": "Phụ kiện bàn làm việc",
    "light": "Phụ kiện bàn làm việc",
    "lightbar": "Phụ kiện bàn làm việc",
    "deskmat": "Phụ kiện bàn làm việc",
    "wrist rest": "Phụ kiện bàn làm việc",
    "accessory": "Phụ kiện bàn làm việc",
    "accessories": "Phụ kiện bàn làm việc",
    "ke tay": "Phụ kiện bàn làm việc",
    "lot ban": "Phụ kiện bàn làm việc",
    "den man hinh": "Phụ kiện bàn làm việc",
    "phu kien ban lam viec": "Phụ kiện bàn làm việc",
    "organizer": "Tổ chức & Vệ sinh",
    "cleaning": "Tổ chức & Vệ sinh",
    "ve sinh": "Tổ chức & Vệ sinh",
    "gon cap": "Tổ chức & Vệ sinh",
    "to chuc & ve sinh": "Tổ chức & Vệ sinh",
}


def escape_ilike(term: str) -> str:
    """Escape ký tự wildcard (\\, %, _) trước khi đưa vào biểu thức ILIKE."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _fold_category_key(text: str) -> str:
    lowered = text.strip().lower().replace("đ", "d")
    decomposed = unicodedata.normalize("NFD", lowered)
    ascii_text = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(ascii_text.split())


def normalize_category_filter(category: str | None) -> str | None:
    """Chuẩn hóa alias danh mục (vd 'keyboard' -> 'Bàn phím cơ') để khớp DB tiếng Việt."""
    if not category or not category.strip():
        return None
    clean = category.strip()
    folded = _fold_category_key(clean)
    if folded in _CATEGORY_ALIASES:
        return _CATEGORY_ALIASES[folded]
    return clean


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


def _fuse_rrf_products(
    vector_hits: list[Product],
    keyword_hits: list[Product],
    q_clean: str,
    k: int,
) -> list[Product]:
    """Trộn kết quả vector + keyword bằng Reciprocal Rank Fusion để không làm rơi keyword_hits."""
    scores: dict[str, float] = defaultdict(float)
    by_sku: dict[str, Product] = {}
    q_low = q_clean.lower()

    for rank, prod in enumerate(vector_hits):
        by_sku[prod.sku] = prod
        scores[prod.sku] += 1.0 / (_RRF_K + rank + 1)

    for rank, prod in enumerate(keyword_hits):
        by_sku.setdefault(prod.sku, prod)
        # Nhích nhẹ cho keyword_hits khớp trực tiếp SKU/tên sản phẩm để không bị chìm dưới vector.
        bonus = 0.0
        if q_low and (prod.sku.lower() == q_low or q_low in prod.sku.lower()):
            bonus = 1.0
        elif q_low and q_low in (prod.name or "").lower():
            bonus = 0.008
        scores[prod.sku] += (1.0 / (_RRF_K + rank + 1)) + bonus

    ranked_skus = sorted(
        by_sku.keys(),
        key=lambda sku: (-scores[sku], 0 if by_sku[sku].stock > 0 else 1, sku),
    )
    return [by_sku[sku] for sku in ranked_skus[:k]]


async def _query_merged_products(
    session: AsyncSession,
    q_clean: str,
    filters: list[Any],
    k: int,
) -> list[Product]:
    vector_hits: list[Product] = []
    if q_clean:
        try:
            q_vec = (await embed([q_clean], kind="query"))[0]
            stmt = (
                select(Product)
                .options(defer(Product.embedding))
                .where(Product.embedding.is_not(None), *filters)
                .order_by(Product.embedding.cosine_distance(q_vec))
                .limit(k)
            )
            vector_hits = list((await session.execute(stmt)).scalars().all())
        except Exception:
            vector_hits = []

    keyword_hits: list[Product] = []
    if q_clean:
        tokens = [t for t in q_clean.split() if len(t) >= 2]
        terms = list(dict.fromkeys([q_clean, *tokens[:4]]))
        kw_clauses = []
        for term in terms:
            pat = f"%{escape_ilike(term)}%"
            kw_clauses.extend(
                [
                    Product.sku.ilike(pat, escape="\\"),
                    Product.name.ilike(pat, escape="\\"),
                    Product.category.ilike(pat, escape="\\"),
                    Product.brand.ilike(pat, escape="\\"),
                    Product.description.ilike(pat, escape="\\"),
                    cast(Product.specs, TEXT).ilike(pat, escape="\\"),
                ]
            )
        kw_stmt = (
            select(Product)
            .options(defer(Product.embedding))
            .where(*filters, or_(*kw_clauses))
            .order_by(Product.stock.desc(), Product.sku.asc())
            .limit(k)
        )
        keyword_hits = list((await session.execute(kw_stmt)).scalars().all())
    elif not vector_hits:
        kw_stmt = (
            select(Product)
            .options(defer(Product.embedding))
            .where(*filters)
            .order_by(Product.sku)
            .limit(k)
        )
        keyword_hits = list((await session.execute(kw_stmt)).scalars().all())

    return _fuse_rrf_products(vector_hits, keyword_hits, q_clean, k)


async def search_products(
    session: AsyncSession,
    query: str,
    category: str | None = None,
    max_price: int | None = None,
    k: int = 5,
) -> list[dict[str, Any]]:
    norm_category = normalize_category_filter(category)
    price_filters = [Product.price <= max_price] if max_price is not None else []
    filters = [*price_filters]
    if norm_category is not None:
        filters.append(Product.category.ilike(f"%{escape_ilike(norm_category)}%", escape="\\"))

    q_clean = query.strip()
    exact_sku = normalize_product_sku(q_clean)
    if exact_sku:
        stmt = (
            select(Product)
            .options(defer(Product.embedding))
            .where(Product.sku == exact_sku, *price_filters)
        )
        merged = list((await session.execute(stmt)).scalars().all())
    else:
        merged = await _query_merged_products(session, q_clean, filters, k)
        if not merged and norm_category is not None and q_clean:
            merged = await _query_merged_products(session, q_clean, price_filters, k)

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
                .options(defer(FAQ.embedding))
                .where(FAQ.embedding.is_not(None))
                .order_by(FAQ.embedding.cosine_distance(q_vec))
                .limit(k)
            )
            vector_hits = list((await session.execute(stmt)).scalars().all())
        except Exception:
            vector_hits = []

    kw_hits: list[FAQ] = []
    if q_clean:
        tokens = [t for t in q_clean.split() if len(t) >= 2]
        terms = list(dict.fromkeys([q_clean, *tokens[:4]]))
        clauses = []
        for term in terms:
            pat = f"%{escape_ilike(term)}%"
            clauses.extend(
                [FAQ.question.ilike(pat, escape="\\"), FAQ.answer.ilike(pat, escape="\\")]
            )
        kw_stmt = select(FAQ).options(defer(FAQ.embedding)).where(or_(*clauses)).limit(k)
        kw_hits = list((await session.execute(kw_stmt)).scalars().all())
    elif not vector_hits:
        kw_stmt = select(FAQ).options(defer(FAQ.embedding)).limit(k)
        kw_hits = list((await session.execute(kw_stmt)).scalars().all())

    scores: dict[int, float] = defaultdict(float)
    by_id: dict[int, FAQ] = {}
    for rank, faq in enumerate(vector_hits):
        by_id[faq.id] = faq
        scores[faq.id] += 1.0 / (_RRF_K + rank + 1)
    for rank, faq in enumerate(kw_hits):
        by_id.setdefault(faq.id, faq)
        scores[faq.id] += 1.0 / (_RRF_K + rank + 1)

    ranked_ids = sorted(by_id.keys(), key=lambda fid: (-scores[fid], fid))
    return [
        {
            "id": by_id[fid].id,
            "topic": by_id[fid].topic,
            "question": by_id[fid].question,
            "answer": by_id[fid].answer,
        }
        for fid in ranked_ids[:k]
    ]
