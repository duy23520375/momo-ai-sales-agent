"""Kịch bản K4: đơn hàng, webhook ngân hàng, biên lai và duyệt phiếu — Python vs Go.

Mỗi bước chạy trên Python (hàm/route thật) rồi trên Go (route tương ứng) với dữ liệu riêng của
từng bên trên cùng DB test; so kết quả sau khi chuẩn hóa mã DH/AP/tx_ref và thời gian.
Chạy trong be/:  PYTHONPATH=. uv run python ../be-go/testdata/parity/k4_scenario.py
Chỉ chạy trên DB test (tạo đơn, trừ tồn, ghi phiếu).
"""

from __future__ import annotations

import os

import asyncio
import json
import random
import re
import sys
from typing import Any

import httpx
from sqlalchemy import text

from app.db import SessionLocal
from app.services.order_core import create_order_in_session
from app.services.receipt_core import ReceiptExtraction, verify_and_reconcile_receipt

PY, GO = "http://127.0.0.1:8012", "http://127.0.0.1:8002"
PAY_KEY = {"Authorization": "Apikey pay-key-test"}
APPR_KEY = {"Authorization": "Bearer appr-key-test"}
RESULTS: list[tuple[str, bool]] = []

_CODE_RE = re.compile(r"\b(DH|AP|BH)-\d{4,}\b")
_DYN_KEYS = {"created_at", "reviewed_at", "received_at", "customer_notified_at", "id", "remaining_stock",
             "tx_ref", "vietqr_url", "url", "add_info", "phone"}

# Mật khẩu Chủ shop của môi trường test (đọc từ OWNER_PASSWORD, không ghi cứng).
OWNER_PASSWORD = os.environ.get("OWNER_PASSWORD", "")


def norm(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: norm(v) for k, v in sorted(value.items()) if k not in _DYN_KEYS}
    if isinstance(value, list):
        return [norm(v) for v in value]
    if isinstance(value, str):
        v = _CODE_RE.sub(lambda m: f"{m[1]}-X", value)
        v = re.sub(r"\bFT\d+[PG]\b", "FT-X", v)
        return re.sub(r"(SEPAY|SIM)-[\w-]+", r"\1-X", v)
    return value


def check(name: str, py: Any, go: Any) -> None:
    ok = norm(py) == norm(go)
    RESULTS.append((name, ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not ok:
        print("   py:", json.dumps(norm(py), ensure_ascii=False)[:900])
        print("   go:", json.dumps(norm(go), ensure_ascii=False)[:900])


def phone() -> str:
    return "09" + "".join(random.choice("0123456789") for _ in range(8))


async def py_order(**kw: Any) -> dict:
    async with SessionLocal() as s:
        return await create_order_in_session(s, **{"installment_months": None, **kw})


def go_order(c: httpx.Client, **kw: Any) -> dict:
    return c.post(f"{GO}/api/_spike/order", json=kw).json()


async def add_artifact(session_id: str, order_code: str) -> None:
    async with SessionLocal() as s, s.begin():
        await s.execute(text("INSERT INTO chat_sessions (id, stage, cart, slots) VALUES (:i, 'consult', '[]', '{}') "
                             "ON CONFLICT DO NOTHING"), {"i": session_id})
        await s.execute(text("INSERT INTO chat_messages (session_id, role, content, trace) VALUES "
                             "(:i, 'assistant', 'x', CAST(:t AS jsonb))"),
                        {"i": session_id, "t": json.dumps({"artifacts": [{"type": "qr", "order_code": order_code}]})})


async def main() -> int:
    c = httpx.Client(timeout=60)
    async with SessionLocal() as s:
        rows = (await s.execute(text("SELECT sku, stock, price FROM products WHERE stock >= 30 ORDER BY sku"))).all()
    if len(rows) < 2:
        print("Cần ít nhất 2 sản phẩm tồn >= 30 trên DB test")
        return 1
    a, b = rows[0][0], rows[1][0]
    oos = await _first_sku("stock = 0")

    base = {"name": "Khách K4", "address": "1 Lê Lợi, Q1", "confirmed_by_user": True}
    cases: dict[str, dict[str, Any]] = {
        "vietqr": {"items": [{"sku": a, "qty": 1}], "payment_method": "vietqr"},
        "cod": {"items": [{"sku": b.lower(), "qty": 2}], "payment_method": "COD"},
        "trả góp 3": {"items": [{"sku": a, "qty": 2}], "payment_method": "tra gop", "installment_months": 3},
        "trả góp thiếu kỳ": {"items": [{"sku": a, "qty": 1}], "payment_method": "installment"},
        "gộp SKU trùng": {"items": [{"sku": a, "qty": 1}, {"sku": a + " ", "qty": 1}], "payment_method": "qr"},
        "chưa xác nhận": {"items": [{"sku": a, "qty": 1}], "payment_method": "vietqr", "confirmed_by_user": False},
        "SĐT sai": {"items": [{"sku": a, "qty": 1}], "payment_method": "vietqr", "phone": "123"},
        "thiếu địa chỉ": {"items": [{"sku": a, "qty": 1}], "payment_method": "vietqr", "address": "  "},
        "PTTT lạ": {"items": [{"sku": a, "qty": 1}], "payment_method": "bitcoin"},
        "SKU lạ": {"items": [{"sku": "ZZ-999", "qty": 1}], "payment_method": "vietqr"},
        "vượt tồn": {"items": [{"sku": a, "qty": 100000}], "payment_method": "vietqr"},
        "qty bool": {"items": [{"sku": a, "qty": True}], "payment_method": "vietqr"},
        "giỏ rỗng": {"items": [], "payment_method": "vietqr"},
        "mã duyệt không khớp": {"items": [{"sku": a, "qty": 1}], "payment_method": "vietqr",
                                "confirmed_quote_approval_code": "AP-0001"},
        "tổng đã đổi": {"items": [{"sku": a, "qty": 1}], "payment_method": "vietqr", "confirmed_quote_total": 1},
    }
    if oos:
        cases["hết hàng"] = {"items": [{"sku": oos, "qty": 1}], "payment_method": "vietqr"}
    made: dict[str, tuple[dict, dict]] = {}
    for name, extra in cases.items():
        kw = {**base, "phone": phone(), **extra}
        py = await py_order(**kw)
        go = go_order(c, **{**kw, "phone": phone() if "phone" not in extra else kw["phone"]})
        check(f"đơn: {name}", py, go)
        made[name] = (py, go)

    # Khách có mật khẩu: không cho chốt đơn bằng SĐT của họ khi chưa đăng nhập.
    p = phone()
    c.post(f"{PY}/api/auth/register", json={"name": "Có TK", "phone": p, "password": "matkhau123"})
    kw = {**base, "phone": p, "items": [{"sku": a, "qty": 1}], "payment_method": "vietqr"}
    check("đơn: SĐT thuộc tài khoản", await py_order(**kw), go_order(c, **kw))

    # --- Webhook SePay trên đơn của từng bên ---
    py_o, go_o = made["vietqr"]
    py_code, go_code, total = py_o["order_code"], go_o["order_code"], py_o["total"]

    def sepay(base_url: str, body: dict, headers: dict | None = None) -> httpx.Response:
        return c.post(f"{base_url}/api/webhooks/sepay", json=body, headers=headers or PAY_KEY)

    def both(name: str, body_for: Any, headers: dict | None = None) -> tuple[dict, dict]:
        rp = sepay(PY, body_for(py_code, "P"), headers)
        rg = sepay(GO, body_for(go_code, "G"), headers)
        check(f"sepay: {name} ({rp.status_code}/{rg.status_code})",
              {"s": rp.status_code, "b": rp.json()}, {"s": rg.status_code, "b": rg.json()})
        return rp.json(), rg.json()

    rid = random.randint(10**8, 10**9)
    both("sai key", lambda code, t: {"id": 1, "transferAmount": 1}, {"Authorization": "Apikey sai"})
    both("thiếu transferAmount", lambda code, t: {"id": 1})
    both("transferAmount bool", lambda code, t: {"id": 1, "transferAmount": True})
    both("tiền ra", lambda code, t: {"id": 1, "transferAmount": 5, "transferType": "out"})
    both("số tiền âm", lambda code, t: {"id": 1, "transferAmount": -5})
    both("thiếu id", lambda code, t: {"transferAmount": 5, "content": code})
    both("lệch tiền", lambda code, t: {"id": f"{t}{rid}1", "transferAmount": total - 1000, "content": f"CK {code}"})
    both("trùng giao dịch", lambda code, t: {"id": f"{t}{rid}1", "transferAmount": total - 1000, "content": f"CK {code}"})
    both("đủ tiền sau lệch", lambda code, t: {"id": f"{t}{rid}2", "transferAmount": total,
                                              "content": code.replace("-", " ")})
    both("chuyển dư", lambda code, t: {"id": f"{t}{rid}3", "transferAmount": 1000, "content": f"{code}"})
    both("không khớp mã", lambda code, t: {"id": f"{t}{rid}4", "transferAmount": 777000, "content": "chuyen tien"})
    both("mã đơn không tồn tại", lambda code, t: {"id": f"{t}{rid}5", "transferAmount": 777000,
                                                  "content": "DH-999999"})

    # --- payment-status / simulate (cần artifact trong phiên) ---
    py_cod, go_cod = made["cod"]
    sid_py, sid_go = f"k4-py-{rid}", f"k4-go-{rid}"
    await add_artifact(sid_py, py_cod["order_code"])
    await add_artifact(sid_go, go_cod["order_code"])
    for label, q in (("đúng phiên", True), ("sai phiên", False)):
        rp = c.get(f"{PY}/api/orders/{py_cod['order_code']}/payment-status",
                   params={"session_id": sid_py if q else "khac"})
        rg = c.get(f"{GO}/api/orders/{go_cod['order_code']}/payment-status",
                   params={"session_id": sid_go if q else "khac"})
        check(f"payment-status {label}", {"s": rp.status_code, "b": rp.json()}, {"s": rg.status_code, "b": rg.json()})
    for label, path in (("thiếu session_id", "/api/orders/DH-0001/payment-status"),
                        ("mã sai", "/api/orders/XX/payment-status?session_id=a")):
        rp, rg = c.get(PY + path), c.get(GO + path)
        check(f"payment-status {label}", {"s": rp.status_code, "b": rp.json()}, {"s": rg.status_code, "b": rg.json()})
    rp = c.post(f"{PY}/api/orders/{py_cod['order_code']}/simulate-payment", json={"session_id": sid_py})
    rg = c.post(f"{GO}/api/orders/{go_cod['order_code']}/simulate-payment", json={"session_id": sid_go})
    check("simulate-payment", {"s": rp.status_code, "b": rp.json()}, {"s": rg.status_code, "b": rg.json()})
    rp = c.post(f"{PY}/api/orders/DH-0001/simulate-payment", json={"session_id": "x", "amount": 0})
    rg = c.post(f"{GO}/api/orders/DH-0001/simulate-payment", json={"session_id": "x", "amount": 0})
    check("simulate-payment amount=0", {"s": rp.status_code, "b": rp.json()}, {"s": rg.status_code, "b": rg.json()})

    # --- Biên lai OCR ---
    py_t3, go_t3 = made["gộp SKU trùng"]
    def rx(**kw: Any) -> ReceiptExtraction:
        return ReceiptExtraction(**kw)
    receipt_cases = {
        "không phải biên lai": (lambda code: rx(is_receipt=False)),
        "mờ": (lambda code: rx(is_readable=False)),
        "chỉnh sửa": (lambda code: rx(tx_ref=f"FT{rid}9", amount=py_t3["total"], memo=code, tamper_suspected=True)),
        "thất bại": (lambda code: rx(tx_ref=f"FT{rid}8", amount=py_t3["total"], memo=code, status="Giao dịch thất bại")),
        "sai nội dung": (lambda code: rx(tx_ref=f"FT{rid}7", amount=py_t3["total"], memo="abc")),
        "sai tiền": (lambda code: rx(tx_ref=f"FT{rid}6", amount=5, memo=code)),
        "chờ ngân hàng": (lambda code: rx(tx_ref=f"FT{rid}5", amount=py_t3["total"], memo=code)),
        "gửi lại cùng mã": (lambda code: rx(tx_ref=f"FT{rid}5", amount=py_t3["total"], memo=code)),
    }
    for name, make in receipt_cases.items():
        py_ex = make(py_t3["order_code"])
        go_ex = make(go_t3["order_code"])
        if name in {"chờ ngân hàng", "gửi lại cùng mã", "chỉnh sửa", "thất bại", "sai nội dung", "sai tiền"}:
            py_ex.tx_ref = (py_ex.tx_ref or "") + "P"
            go_ex.tx_ref = (go_ex.tx_ref or "") + "G"
        py = await verify_and_reconcile_receipt(order_code=py_t3["order_code"], image_ref="img_x", extracted=py_ex)
        go = c.post(f"{GO}/api/_spike/receipt", json={"order_code": go_t3["order_code"], "image_ref": "img_x",
                                                         "extracted": go_ex.model_dump()}).json()
        check(f"biên lai: {name}", py, go)

    # --- Duyệt phiếu ---
    owner_py = c.post(f"{PY}/api/admin/auth/login", json={"username": "0909000999", "password": OWNER_PASSWORD})
    token = owner_py.json().get("token") if owner_py.status_code == 200 else None
    if token:
        hdr = {"Authorization": f"Bearer {token}"}
        lp = c.get(f"{PY}/api/approvals", params={"limit": 5}, headers=hdr)
        lg = c.get(f"{GO}/api/approvals", params={"limit": 5}, headers=hdr)
        check("danh sách phiếu (5 mới nhất)", {"s": lp.status_code, "n": len(lp.json()["items"])},
              {"s": lg.status_code, "n": len(lg.json()["items"])})
        # Phiếu "không khớp mã" mỗi bên: từ chối ở Python, từ chối ở Go.
        async with SessionLocal() as s:
            rows = (await s.execute(text(
                "SELECT code, comments FROM tickets WHERE kind='approval' AND status='pending' AND order_code IS NULL "
                "AND summary LIKE :p ORDER BY id DESC LIMIT 4"), {"p": f"%{rid}4%"})).all()
        codes = {("P" if f"P{rid}4" in json.dumps(r[1]) else "G"): r[0] for r in rows}
        if len(codes) == 2:
            rp = c.post(f"{PY}/api/approvals/{codes['P']}/reject", json={"reviewer_note": "không rõ"}, headers=hdr)
            rg = c.post(f"{GO}/api/approvals/{codes['G']}/reject", json={"reviewer_note": "không rõ"}, headers=hdr)
            check("từ chối phiếu chưa khớp", {"s": rp.status_code, "b": rp.json()}, {"s": rg.status_code, "b": rg.json()})
            rp = c.post(f"{PY}/api/approvals/{codes['P']}/approve", headers=hdr)
            rg = c.post(f"{GO}/api/approvals/{codes['G']}/approve", headers=hdr)
            check("duyệt lại phiếu đã xử lý → 409", {"s": rp.status_code, "b": rp.json()},
                  {"s": rg.status_code, "b": rg.json()})
            rp = c.post(f"{PY}/api/webhooks/approval-decided", json={"code": codes["P"]}, headers=APPR_KEY)
            rg = c.post(f"{GO}/api/webhooks/approval-decided", json={"code": codes["G"]}, headers=APPR_KEY)
            check("webhook đồng bộ thông báo", {"s": rp.status_code, "b": rp.json()}, {"s": rg.status_code, "b": rg.json()})
        for path, body in (("/api/approvals/XX-1/approve", None), ("/api/approvals/AP-999999/approve", None),
                           ("/api/approvals/AP-999999/approve", {"approved_discount_pct": 99})):
            rp = c.post(PY + path, json=body, headers=hdr)
            rg = c.post(GO + path, json=body, headers=hdr)
            check(f"duyệt lỗi {path} {body}", {"s": rp.status_code, "b": rp.json()}, {"s": rg.status_code, "b": rg.json()})
        for q in ({"status": "lạ"}, {"approval_kind": "lạ"}, {"limit": 0}, {"status": "pending", "approval_kind": "bill"}):
            rp = c.get(f"{PY}/api/approvals", params=q, headers=hdr)
            rg = c.get(f"{GO}/api/approvals", params=q, headers=hdr)
            same_shape = {"s": rp.status_code, "t": rp.json().get("total") if rp.status_code == 200 else rp.json()}
            check(f"lọc phiếu {q}", same_shape,
                  {"s": rg.status_code, "t": rg.json().get("total") if rg.status_code == 200 else rg.json()})

    passed = sum(ok for _, ok in RESULTS)
    print(f"{passed}/{len(RESULTS)} PASS")
    return 0 if passed == len(RESULTS) else 1


async def _first_sku(cond: str) -> str | None:
    async with SessionLocal() as s:
        return (await s.execute(text(f"SELECT sku FROM products WHERE {cond} ORDER BY sku LIMIT 1"))).scalar()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
