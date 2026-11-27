import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import text

from app.db import SessionLocal
from app.models import FAQ, Customer, KBEdge, Order, PaymentReceipt, Product, Ticket
from app.rag.embedder_client import embed
from app.services.auth_core import hash_password

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
BATCH_SIZE = 32


def _load_json(filename: str) -> list[dict[str, Any]]:
    path = DATA_DIR / filename
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


async def _embed_batched(texts: list[str]) -> list[list[float]]:
    vectors: list[list[float]] = []
    for i in range(0, len(texts), BATCH_SIZE):
        batch = texts[i : i + BATCH_SIZE]
        vectors.extend(await embed(batch, kind="passage"))
    return vectors


async def seed() -> None:
    products_raw = _load_json("products.json")
    faqs_raw = _load_json("faqs.json")
    edges_raw = _load_json("edges.json")
    customers_raw = _load_json("customers.json")
    orders_raw = _load_json("orders.json")
    receipts_raw = _load_json("payment_receipts.json")
    tickets_raw = _load_json("tickets.json")

    product_texts = [
        (
            f"{p['name']} | {p['category']} | {p['brand']} | "
            f"{p['description']} | {json.dumps(p.get('specs', {}), ensure_ascii=False)}"
        )
        for p in products_raw
    ]
    faq_texts = [f"{f['question']}\n{f['answer']}" for f in faqs_raw]

    product_vecs = await _embed_batched(product_texts) if product_texts else []
    faq_vecs = await _embed_batched(faq_texts) if faq_texts else []
    now_utc = datetime.now(UTC)

    async with SessionLocal() as session:
        await session.execute(
            text(
                "TRUNCATE TABLE chat_messages, chat_sessions, payment_receipts, "
                "orders, tickets, customers, kb_edges, faqs, products RESTART IDENTITY CASCADE"
            )
        )

        for prod_data, vec in zip(products_raw, product_vecs, strict=True):
            session.add(Product(**prod_data, embedding=vec))

        faq_objs: list[FAQ] = []
        for faq_data, vec in zip(faqs_raw, faq_vecs, strict=True):
            faq = FAQ(**faq_data, embedding=vec)
            session.add(faq)
            faq_objs.append(faq)

        await session.flush()

        for edge_data in edges_raw:
            dst_id = edge_data.get("dst_id")
            if dst_id is None and "dst_faq_index" in edge_data:
                dst_id = str(faq_objs[int(edge_data["dst_faq_index"])].id)
            src_id = edge_data.get("src_id")
            if src_id is None and "src_faq_index" in edge_data:
                src_id = str(faq_objs[int(edge_data["src_faq_index"])].id)
            session.add(
                KBEdge(
                    src_type=edge_data["src_type"],
                    src_id=str(src_id),
                    rel=edge_data["rel"],
                    dst_type=edge_data["dst_type"],
                    dst_id=str(dst_id),
                )
            )

        demo_password = os.getenv("DEMO_CUSTOMER_PASSWORD", "").strip()
        phone_to_customer: dict[str, Customer] = {}
        for cust_data in customers_raw:
            payload = dict(cust_data)
            if demo_password and not payload.get("password_hash"):
                # Tùy chọn gán mật khẩu cho khách mẫu khi chủ máy đặt DEMO_CUSTOMER_PASSWORD.
                # Khi để trống: password_hash=None để kịch bản nhận diện khách quen qua chat vẫn
                # chạy tự nhiên, còn /api/auth/register đã từ chối 409 với mọi SĐT tồn tại sẵn.
                payload["password_hash"] = hash_password(demo_password)
            cust = Customer(**payload)
            session.add(cust)
            phone_to_customer[cust.phone] = cust

        await session.flush()

        for ord_data in orders_raw:
            payload = dict(ord_data)
            cust_phone = payload.pop("customer_phone", None)
            days_ago = payload.pop("days_ago", None)
            if days_ago is not None and "created_at" not in payload:
                payload["created_at"] = now_utc - timedelta(days=int(days_ago))
            customer_id = (
                phone_to_customer[cust_phone].id if cust_phone in phone_to_customer else None
            )
            session.add(Order(**payload, customer_id=customer_id))

        for rec_data in receipts_raw:
            session.add(PaymentReceipt(**rec_data))

        for tkt_data in tickets_raw:
            session.add(Ticket(**tkt_data))

        await session.commit()

    print(
        f"Seeded: {len(products_raw)} products, {len(faqs_raw)} faqs, "
        f"{len(edges_raw)} edges, {len(customers_raw)} customers, "
        f"{len(orders_raw)} orders, {len(receipts_raw)} receipts, {len(tickets_raw)} tickets"
    )


if __name__ == "__main__":
    asyncio.run(seed())
