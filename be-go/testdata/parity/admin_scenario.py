"""Kịch bản K6: 15 thao tác /api/admin/* — Python vs Go trên cùng DB test (đọc so trực tiếp; ghi so
theo cặp đối tượng riêng của mỗi bên).
Dùng: python be-go/testdata/parity/admin_scenario.py
"""

from __future__ import annotations

import os

import json
import re
import sys
from typing import Any

import httpx

PY, GO = "http://127.0.0.1:8012", "http://127.0.0.1:8002"
RESULTS: list[bool] = []
_DYN = {"token", "reviewed_at", "customer_notified_at"}

# Mật khẩu Chủ shop của môi trường test (đọc từ OWNER_PASSWORD, không ghi cứng).
OWNER_PASSWORD = os.environ.get("OWNER_PASSWORD", "")


def norm(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: norm(x) for k, x in sorted(v.items()) if k not in _DYN}
    if isinstance(v, list):
        return [norm(x) for x in v]
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


def check(name: str, py: httpx.Response, go: httpx.Response, *, shape_only: bool = False) -> None:
    a = {"s": py.status_code, "b": norm(py.json())}
    b = {"s": go.status_code, "b": norm(go.json())}
    if shape_only:
        a["b"] = sorted(a["b"]) if isinstance(a["b"], dict) else type(a["b"]).__name__
        b["b"] = sorted(b["b"]) if isinstance(b["b"], dict) else type(b["b"]).__name__
    ok = a == b
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not ok:
        print("   py:", json.dumps(a, ensure_ascii=False)[:1500])
        print("   go:", json.dumps(b, ensure_ascii=False)[:1500])


def main() -> int:
    c = httpx.Client(timeout=60)
    both = lambda m, p, **kw: (c.request(m, PY + p, **kw), c.request(m, GO + p, **kw))  # noqa: E731

    check("auth/config", *both("GET", "/api/admin/auth/config"))
    check("login sai", *both("POST", "/api/admin/auth/login", json={"username": "0909000999", "password": "x"}))
    check("login thiếu trường", *both("POST", "/api/admin/auth/login", json={"username": "a"}))
    check("demo login (tắt)", *both("POST", "/api/admin/auth/demo"))
    lp, lg = both("POST", "/api/admin/auth/login", json={"username": "0909000999", "password": OWNER_PASSWORD})
    check("login đúng", lp, lg)
    hdr = {"Authorization": f"Bearer {lp.json()['token']}"}
    hdr_go = {"Authorization": f"Bearer {lg.json()['token']}"}
    check("token Go dùng ở Python", c.get(PY + "/api/admin/me", headers=hdr_go), c.get(GO + "/api/admin/me", headers=hdr))
    for path in ("/api/admin/me", "/api/admin/overview", "/api/admin/orders", "/api/admin/inventory",
                 "/api/admin/tickets", "/api/admin/approvals", "/api/admin/traces"):
        check(f"{path} không token", *both("GET", path))
    reads = [
        "/api/admin/me", "/api/admin/overview",
        "/api/admin/orders?limit=15", "/api/admin/orders?payment_status=paid&limit=5",
        "/api/admin/orders?payment_status=lạ", "/api/admin/orders?q=Lê%20Lợi&limit=5", "/api/admin/orders?limit=0",
        "/api/admin/inventory", "/api/admin/inventory?stock_filter=alert", "/api/admin/inventory?stock_filter=out_of_stock",
        "/api/admin/inventory?stock_filter=low_stock&q=hub", "/api/admin/inventory?stock_filter=lạ",
        "/api/admin/tickets", "/api/admin/tickets?status=open&limit=3", "/api/admin/tickets?status=lạ",
        "/api/admin/approvals?limit=10", "/api/admin/approvals?status=pending&approval_kind=receipt_review&limit=10",
        "/api/admin/approvals?approval_kind=b2b_discount", "/api/admin/approvals?status=xyz",
        "/api/admin/traces?limit=5", "/api/admin/traces?only_flagged=true&limit=5", "/api/admin/traces?only_flagged=abc",
    ]
    for path in reads:
        check(f"GET {path}", *both("GET", path, headers=hdr))

    # preview-discount trên phiếu b2b mới nhất (nếu có) và các ca lỗi.
    aps = c.get(PY + "/api/admin/approvals?approval_kind=b2b_discount&limit=5", headers=hdr).json()["items"]
    target = aps[0]["code"] if aps else "AP-0001"
    for q in (f"/api/admin/approvals/{target}/preview-discount?pct=15", f"/api/admin/approvals/{target}/preview-discount",
              f"/api/admin/approvals/{target}/preview-discount?pct=99", "/api/admin/approvals/XX/preview-discount?pct=10",
              "/api/admin/approvals/AP-999999/preview-discount?pct=10"):
        check(f"GET {q}", *both("GET", q, headers=hdr))

    # PATCH phiếu bảo hành: mỗi bên đổi trạng thái 1 phiếu riêng (2 phiếu mới nhất).
    tickets = c.get(PY + "/api/admin/tickets?limit=2", headers=hdr).json()["items"]
    if len(tickets) == 2:
        body = {"status": "in_progress", "owner_note": "Đã nhận máy"}
        rp = c.patch(f"{PY}/api/admin/tickets/{tickets[0]['code']}", json=body, headers=hdr)
        rg = c.patch(f"{GO}/api/admin/tickets/{tickets[1]['code']}", json=body, headers=hdr)
        a = {k: v for k, v in rp.json().items() if k not in {"code", "comments", "created_at", "summary", "order_code",
                                                              "priority", "customer_phone", "sku"}}
        b = {k: v for k, v in rg.json().items() if k not in {"code", "comments", "created_at", "summary", "order_code",
                                                              "priority", "customer_phone", "sku"}}
        ok = rp.status_code == rg.status_code and a == b and rp.json()["comments"][-1]["text"] == rg.json()["comments"][-1]["text"]
        RESULTS.append(ok)
        print(f"{'PASS' if ok else 'FAIL'}  PATCH phiếu bảo hành")
    for code, body in (("XX-1", {"status": "open"}), ("BH-999999", {"status": "open"}), ("BH-0001", {"status": "lạ"})):
        check(f"PATCH {code} {body}", *both("PATCH", f"/api/admin/tickets/{code}", json=body, headers=hdr))

    for question in ("Doanh thu tuần này", "Top 5 sản phẩm bán chạy tháng này", "Sản phẩm nào sắp hết hàng?",
                     "Sản phẩm nào tồn kho nhiều?", "Tổng quan tuần này", "doanh thu tháng này so với tháng trước",
                     "xin chào", ""):
        check(f"assistant: {question!r}", *both("POST", "/api/admin/assistant", json={"question": question}, headers=hdr))

    print(f"{sum(RESULTS)}/{len(RESULTS)} PASS")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
