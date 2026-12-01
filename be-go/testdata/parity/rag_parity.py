"""Đối chiếu top-k RAG giữa be/app/rag/retrieve.py và route /api/_spike/rag của Go.

Chạy trong thư mục be/ (để import app.*), cùng DATABASE_URL/EMBEDDER_URL với Go:
    uv run python ../be-go/testdata/parity/rag_parity.py [--go http://127.0.0.1:8002]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

import httpx

from app.db import SessionLocal
from app.rag.retrieve import search_faqs, search_products

PRODUCT_CASES = [
    {"q": "KB-001"},
    {"q": "kb001"},
    {"q": "hub-003"},
    {"q": "KB-999"},
    {"q": "bàn phím cơ cho macbook"},
    {"q": "ban phim co khong day"},
    {"q": "chuột không dây"},
    {"q": "hub usb-c", "category": "hub"},
    {"q": "tai nghe chống ồn", "max_price": 2000000},
    {"q": "sạc nhanh", "category": "charger", "max_price": 500000},
    {"q": "đèn treo màn hình"},
    {"q": "arm màn hình 27 inch", "category": "Giá đỡ & Arm màn hình"},
    {"q": "webcam 4k"},
    {"q": "xyzxyz không tồn tại"},
    {"q": "", "category": "keyboard"},
    {"q": "50%_\\ ký tự đặc biệt"},
    {"q": "keyboard", "category": "mouse"},
    {"q": "KB-001", "max_price": 1000},
    {"q": "lót chuột", "max_price": 0},
]
FAQ_CASES = ["bảo hành bao lâu", "doi tra", "trả góp 0%", "giao hàng", "", "xuất hóa đơn VAT"]


async def py_products(case: dict) -> list:
    async with SessionLocal() as s:
        return await search_products(
            s, case["q"], category=case.get("category"), max_price=case.get("max_price"), k=5
        )


async def py_faqs(q: str) -> list:
    async with SessionLocal() as s:
        return await search_faqs(s, q, k=3)


async def main(go: str) -> int:
    failed = total = 0
    async with httpx.AsyncClient(timeout=30) as client:
        for case in PRODUCT_CASES:
            total += 1
            py = await py_products(case)
            params = {k: v for k, v in case.items() if v is not None}
            go_res = (await client.get(f"{go}/api/_spike/rag", params=params)).json()
            ok = json.dumps(py, sort_keys=True) == json.dumps(go_res, sort_keys=True)
            failed += not ok
            print(f"{'PASS' if ok else 'FAIL'}  products {case}  py={[p['sku'] for p in py]}"
                  f" go={[p['sku'] for p in go_res]}")
        for q in FAQ_CASES:
            total += 1
            py = await py_faqs(q)
            go_res = (await client.get(f"{go}/api/_spike/rag", params={"q": q, "kind": "faq"})).json()
            ok = py == go_res
            failed += not ok
            print(f"{'PASS' if ok else 'FAIL'}  faq {q!r}  py={[f['id'] for f in py]}"
                  f" go={[f['id'] for f in go_res]}")
    print(f"{total - failed}/{total} PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--go", default="http://127.0.0.1:8002")
    sys.exit(asyncio.run(main(ap.parse_args().go)))
