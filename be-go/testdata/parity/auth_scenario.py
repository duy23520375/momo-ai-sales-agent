"""Kịch bản K3: token/hash chéo runtime Python ↔ Go trên cùng DB test và cùng AUTH_SECRET.

Dùng: python be-go/testdata/parity/auth_scenario.py [--py URL] [--go URL]
Tạo khách mới với SĐT ngẫu nhiên (chỉ chạy trên DB test).
"""

from __future__ import annotations

import os

import argparse
import random
import sys

import httpx

PASS: list[str] = []
FAIL: list[str] = []

# Mật khẩu Chủ shop của môi trường test (đọc từ OWNER_PASSWORD, không ghi cứng).
OWNER_PASSWORD = os.environ.get("OWNER_PASSWORD", "")


def check(name: str, cond: bool, detail: object = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + ("" if cond else f"\n   {detail}"))


def phone() -> str:
    return "09" + "".join(random.choice("0123456789") for _ in range(8))


def strip(body: dict) -> dict:
    return {k: v for k, v in body.items() if k not in {"token"}}


def main(py: str, go: str) -> int:
    c = httpx.Client(timeout=30)
    bearer = lambda t: {"Authorization": f"Bearer {t}"}  # noqa: E731

    # 1. Đăng ký ở Python, dùng token ở Go.
    p1 = phone()
    r = c.post(f"{py}/api/auth/register", json={"name": "Khách K3", "phone": p1,
               "password": "matkhau123", "address": "12 Lý Tự Trọng [Q1]"})
    check("python register 201", r.status_code == 201, r.text)
    t_py = r.json()["token"]
    me_py = c.get(f"{py}/api/auth/me", headers=bearer(t_py)).json()
    me_go = c.get(f"{go}/api/auth/me", headers=bearer(t_py))
    check("token Python dùng được ở Go", me_go.status_code == 200 and me_go.json() == me_py,
          (me_go.status_code, me_go.text, me_py))

    # 2. Đăng nhập ở Go (verify hash scrypt do Python tạo), token Go dùng ở Python.
    r = c.post(f"{go}/api/auth/login", json={"phone": p1, "password": "matkhau123"})
    check("Go verify hash Python", r.status_code == 200, r.text)
    t_go = r.json()["token"]
    r = c.get(f"{py}/api/auth/me", headers=bearer(t_go))
    check("token Go dùng được ở Python", r.status_code == 200 and r.json() == me_py, r.text)

    # 3. Đăng ký ở Go, đăng nhập ở Python (hash scrypt do Go tạo).
    p2 = phone()
    r = c.post(f"{go}/api/auth/register", json={"name": "  Khách\tGo  ", "phone": p2,
               "password": "matkhau456", "email": "go@example.com"})
    check("Go register 201", r.status_code == 201, r.text)
    go_customer = r.json()["customer"]
    r = c.post(f"{py}/api/auth/login", json={"phone": "+84" + p2[1:], "password": "matkhau456"})
    check("Python verify hash Go", r.status_code == 200, r.text)
    check("hồ sơ đăng ký Go == Python đọc lại",
          {k: v for k, v in r.json()["customer"].items() if k != "created_at"}
          == {k: v for k, v in go_customer.items() if k != "created_at"},
          (r.json()["customer"], go_customer))
    check("created_at định dạng isoformat", r.json()["customer"]["created_at"] == go_customer["created_at"],
          (r.json()["customer"]["created_at"], go_customer["created_at"]))

    # 4. Trùng SĐT → 409 ở cả hai.
    for base in (py, go):
        r = c.post(f"{base}/api/auth/register", json={"name": "X", "phone": p2, "password": "matkhau999"})
        check(f"trùng SĐT 409 ({base[-4:]})", r.status_code == 409, r.text)

    # 5. PATCH ở Go, đọc ở Python.
    patch = {"name": "Tên mới", "email": "", "customer_type": "doanh nghiệp", "company": "Cty [A]",
             "address": "", "device": "MacBook Air M2"}
    r_go = c.patch(f"{go}/api/auth/me", json=patch, headers=bearer(t_go))
    r_py = c.get(f"{py}/api/auth/me", headers=bearer(t_go))
    check("PATCH Go == GET Python", r_go.status_code == 200 and r_go.json() == r_py.json(),
          (r_go.text, r_py.text))

    # 6. Đổi mật khẩu ở Go thu hồi token cũ ở Python.
    r = c.post(f"{go}/api/auth/me/password", json={"current_password": "matkhau123",
               "new_password": "matkhaumoi1"}, headers=bearer(t_py))
    check("đổi mật khẩu Go 200", r.status_code == 200, r.text)
    t_new = r.json()["token"]
    check("token cũ bị thu hồi ở Python",
          c.get(f"{py}/api/auth/me", headers=bearer(t_py)).status_code == 401)
    check("token mới dùng được ở Python",
          c.get(f"{py}/api/auth/me", headers=bearer(t_new)).status_code == 200)

    # 7. Đơn của tôi (rỗng) giống nhau.
    a = c.get(f"{py}/api/auth/me/orders", headers=bearer(t_new)).json()
    b = c.get(f"{go}/api/auth/me/orders", headers=bearer(t_new)).json()
    check("me/orders", a == b, (a, b))

    # 8. Token Chủ shop chéo runtime.
    r = c.post(f"{py}/api/admin/auth/login", json={"username": "0909000999", "password": OWNER_PASSWORD})
    if r.status_code == 200:
        owner = r.json()["token"]
        r2 = c.get(f"{go}/api/admin/me", headers=bearer(owner))
        check("token Chủ shop Python dùng ở Go", r2.status_code == 200 and r2.json() == c.get(
            f"{py}/api/admin/me", headers=bearer(owner)).json(), r2.text)
        r3 = c.get(f"{go}/api/admin/me", headers=bearer(t_new))
        check("token khách gọi admin Go → 403", r3.status_code == 403, r3.text)

    print(f"{len(PASS)}/{len(PASS) + len(FAIL)} PASS")
    return 1 if FAIL else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--py", default="http://127.0.0.1:8012")
    ap.add_argument("--go", default="http://127.0.0.1:8002")
    a = ap.parse_args()
    sys.exit(main(a.py, a.go))
