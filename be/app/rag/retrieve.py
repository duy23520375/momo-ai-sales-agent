import logging
import math
import unicodedata
from collections import defaultdict
from typing import Any

from sqlalchemy import Select, and_, cast, func, literal, or_, select, union_all
from sqlalchemy.dialects.postgresql import TEXT, aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, defer

from app.config import settings
from app.models import FAQ, KBEdge, Product
from app.rag.embedder_client import embed
from app.rag.sku import normalize_product_sku

logger = logging.getLogger(__name__)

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


_SRC_VECTOR, _SRC_KEYWORD, _SRC_EXACT = 0, 1, 2


def _keyword_terms(q_clean: str) -> list[str]:
    tokens = [t for t in q_clean.split() if len(t) >= 2]
    return list(dict.fromkeys([q_clean, *tokens[:4]]))


def _ranked_ids(id_col: Any, src: int, order_by: list[Any], where: list[Any], k: int) -> Select:
    """Top-k id kèm nhãn nguồn + thứ hạng (row_number) để trộn RRF ở Python."""
    rnk = func.row_number().over(order_by=order_by).label("rnk")
    return (
        select(id_col.label("id"), literal(src).label("src"), rnk)
        .where(*where)
        .order_by(rnk)
        .limit(k)
    )


def _union(parts: list[Select]) -> Any:
    return (parts[0] if len(parts) == 1 else union_all(*parts)).subquery("cand")


def _edges_column() -> Any:
    """Cạnh 1-hop của sản phẩm + tên sản phẩm đích, gom JSON ngay trong cùng câu truy vấn."""
    dst = aliased(Product, name="dst_product")
    return (
        select(
            func.json_agg(
                aggregate_order_by(
                    func.json_build_array(KBEdge.dst_type, KBEdge.dst_id, KBEdge.rel, dst.name),
                    KBEdge.id,
                )
            )
        )
        .select_from(KBEdge)
        .outerjoin(dst, and_(KBEdge.dst_type == "product", dst.sku == KBEdge.dst_id))
        .where(KBEdge.src_type == "product", KBEdge.src_id == Product.sku)
        .correlate(Product)
        .scalar_subquery()
        .label("edges")
    )


def _hybrid_products_stmt(
    q_clean: str, q_vec: list[float] | None, filters: list[Any], k: int
) -> Select:
    """Một câu SQL duy nhất: vector top-k ∪ keyword top-k, kèm cạnh GraphRAG."""
    parts: list[Select] = []
    if q_vec is not None:
        parts.append(
            _ranked_ids(
                Product.sku,
                _SRC_VECTOR,
                [Product.embedding.cosine_distance(q_vec)],
                [Product.embedding.is_not(None), *filters],
                k,
            )
        )
    if q_clean:
        kw_clauses = []
        for term in _keyword_terms(q_clean):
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
        parts.append(
            _ranked_ids(
                Product.sku,
                _SRC_KEYWORD,
                [Product.stock.desc(), Product.sku.asc()],
                [*filters, or_(*kw_clauses)],
                k,
            )
        )
    else:
        # Không có từ khóa: duyệt theo bộ lọc, xếp theo SKU.
        parts.append(_ranked_ids(Product.sku, _SRC_KEYWORD, [Product.sku.asc()], filters, k))

    cand = _union(parts)
    return (
        select(Product, cand.c.src, cand.c.rnk, _edges_column())
        .join(cand, cand.c.id == Product.sku)
        .options(defer(Product.embedding))
    )


def _split_by_source(rows: list[Any]) -> dict[int, list[Any]]:
    """Tách các dòng (entity, src, rnk, ...) theo nguồn, giữ đúng thứ hạng trong từng nguồn."""
    buckets: dict[int, list[tuple[int, Any]]] = defaultdict(list)
    for row in rows:
        buckets[int(row[1])].append((int(row[2]), row[0]))
    return {src: [ent for _, ent in sorted(items, key=lambda i: i[0])] for src, items in
            buckets.items()}


def _graph_links(edges: list[Any]) -> tuple[list[dict[str, str]], list[str]]:
    related: list[dict[str, str]] = []
    seen_products: set[str] = set()
    faq_ids: list[str] = []
    for dst_type, dst_id, rel, dst_name in edges:
        if dst_type == "product":
            if dst_id in seen_products:
                continue
            seen_products.add(dst_id)
            # Sản phẩm đích không còn trong kho → không gợi ý.
            if dst_name is not None:
                related.append({"sku": dst_id, "name": dst_name, "rel": rel})
        elif dst_type == "faq" and dst_id not in faq_ids:
            faq_ids.append(dst_id)
    return related, faq_ids


def _valid_query_vector(raw: Any) -> list[float] | None:
    """Vector hợp lệ: đúng số chiều, mọi phần tử là số hữu hạn (bool không tính là số)."""
    if not isinstance(raw, list) or len(raw) != settings.embed_dim:
        return None
    for value in raw:
        if isinstance(value, bool) or not isinstance(value, int | float):
            return None
        if not math.isfinite(value):
            return None
    return [float(value) for value in raw]


async def _embed_query(q_clean: str) -> list[float] | None:
    if not q_clean:
        return None
    try:
        vectors = await embed([q_clean], kind="query")
        raw = vectors[0] if isinstance(vectors, list) and vectors else None
    except Exception:
        # Embedder lỗi/quá tải: vẫn trả kết quả từ khóa thay vì làm hỏng lượt chat.
        return None
    vector = _valid_query_vector(raw)
    if vector is None:
        # Vector hỏng nằm chung câu SQL với nhánh từ khóa: bỏ nhánh vector để từ khóa vẫn chạy.
        logger.warning("Embedder returned an invalid query vector; using keyword search only.")
    return vector


async def search_products(
    session: AsyncSession,
    query: str,
    category: str | None = None,
    max_price: int | None = None,
    k: int = 5,
) -> list[dict[str, Any]]:
    """GraphRAG hybrid: mỗi lần tra cứu chỉ 1 câu SQL (2 nếu phải nới bộ lọc danh mục)."""
    norm_category = normalize_category_filter(category)
    price_filters = [Product.price <= max_price] if max_price is not None else []
    filters = [*price_filters]
    if norm_category is not None:
        filters.append(Product.category.ilike(f"%{escape_ilike(norm_category)}%", escape="\\"))

    q_clean = query.strip()
    exact_sku = normalize_product_sku(q_clean)
    if exact_sku:
        stmt = (
            select(Product, literal(_SRC_EXACT), literal(1), _edges_column())
            .options(defer(Product.embedding))
            .where(Product.sku == exact_sku, *price_filters)
        )
        rows = (await session.execute(stmt)).all()
        merged = _split_by_source(rows).get(_SRC_EXACT, [])
    else:
        q_vec = await _embed_query(q_clean)
        rows = (await session.execute(_hybrid_products_stmt(q_clean, q_vec, filters, k))).all()
        if not rows and norm_category is not None and q_clean:
            stmt = _hybrid_products_stmt(q_clean, q_vec, price_filters, k)
            rows = (await session.execute(stmt)).all()
        by_src = _split_by_source(rows)
        merged = _fuse_rrf_products(
            by_src.get(_SRC_VECTOR, []), by_src.get(_SRC_KEYWORD, []), q_clean, k
        )

    if not merged:
        return []

    merged.sort(
        key=lambda p: (
            0 if q_clean and p.sku.lower() == q_clean.lower() else (1 if p.stock > 0 else 2)
        )
    )

    edges_by_sku: dict[str, list[Any]] = {}
    for row in rows:
        edges_by_sku.setdefault(row[0].sku, list(row[3] or []))

    results: list[dict[str, Any]] = []
    for p in merged:
        related, faq_ids = _graph_links(edges_by_sku.get(p.sku, []))
        results.append(_serialize_product(p, related=related, faq_ids=faq_ids))
    return results


async def search_faqs(session: AsyncSession, query: str, k: int = 3) -> list[dict[str, Any]]:
    """Hybrid FAQ (vector ∪ keyword) gộp 1 câu SQL rồi trộn RRF."""
    q_clean = query.strip()
    q_vec = await _embed_query(q_clean)

    parts: list[Select] = []
    if q_vec is not None:
        parts.append(
            _ranked_ids(
                FAQ.id,
                _SRC_VECTOR,
                [FAQ.embedding.cosine_distance(q_vec)],
                [FAQ.embedding.is_not(None)],
                k,
            )
        )
    if q_clean:
        clauses = []
        for term in _keyword_terms(q_clean):
            pat = f"%{escape_ilike(term)}%"
            clauses.extend(
                [FAQ.question.ilike(pat, escape="\\"), FAQ.answer.ilike(pat, escape="\\")]
            )
        parts.append(_ranked_ids(FAQ.id, _SRC_KEYWORD, [FAQ.id.asc()], [or_(*clauses)], k))
    else:
        parts.append(_ranked_ids(FAQ.id, _SRC_KEYWORD, [FAQ.id.asc()], [], k))

    cand = _union(parts)
    stmt = (
        select(FAQ, cand.c.src, cand.c.rnk)
        .join(cand, cand.c.id == FAQ.id)
        .options(defer(FAQ.embedding))
    )
    by_src = _split_by_source((await session.execute(stmt)).all())
    vector_hits = by_src.get(_SRC_VECTOR, [])
    kw_hits = by_src.get(_SRC_KEYWORD, [])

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
