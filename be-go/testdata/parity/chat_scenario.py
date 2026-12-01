"""Kịch bản K5: /api/chat/stream + lịch sử phiên ở LLM_MODE=mock, Python vs Go.

So chuỗi frame SSE (event + data, bỏ turn_id), rồi so GET /api/chat/sessions/{id}.
Dùng: python be-go/testdata/parity/chat_scenario.py
"""

from __future__ import annotations

import json
import random
import re
import sys
from typing import Any

import httpx

PY, GO = "http://127.0.0.1:8012", "http://127.0.0.1:8002"
RESULTS: list[bool] = []
_DYN = {"turn_id", "created_at", "id", "latency_ms", "duration_ms", "session_id", "tx_ref"}


def norm(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: norm(x) for k, x in sorted(v.items()) if k not in _DYN}
    if isinstance(v, list):
        return [norm(x) for x in v]
    if isinstance(v, str):
        v = re.sub(r"\b(DH|AP|BH)-\d{4,}\b", r"\1-X", v)
        return re.sub(r"MOCK-[A-Z0-9_]+", "MOCK-X", v)
    return v


def stream(c: httpx.Client, base: str, body: dict, headers: dict | None = None) -> dict:
    with c.stream("POST", f"{base}/api/chat/stream", json=body, headers=headers) as r:
        if r.status_code != 200:
            r.read()
            return {"status": r.status_code, "body": r.json()}
        frames, event = [], None
        for line in r.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                frames.append({"event": event, "data": json.loads(line[6:])})
        return {"status": 200, "frames": frames}


def check(name: str, py: Any, go: Any) -> None:
    ok = norm(py) == norm(go)
    RESULTS.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not ok:
        print("   py:", json.dumps(norm(py), ensure_ascii=False)[:1500])
        print("   go:", json.dumps(norm(go), ensure_ascii=False)[:1500])


def main() -> int:
    c = httpx.Client(timeout=60)
    tag = random.randint(10**6, 10**7)
    convo = [
        {"message": "tư vấn bàn phím cơ cho macbook"},
        {"message": "KB-001"},
        {"message": "giá kb001 bao nhiêu"},
        {"message": "so sánh KB-001 và KB-002"},
        {"message": "xyz không có"},
        {"message": "chuột không dây dưới 1 triệu"},
        {"message": "", "image_ref": "sample:desk_setup_sample.png"},
        {"message": "bill chuyển khoản DH-0005", "image_ref": "sample:bill_valid_DH0005.png"},
        {"message": "", "image_ref": "sample:bill_wrong_amount_DH0005.png"},
    ]
    sid_py, sid_go = f"k5-py-{tag}", f"k5-go-{tag}"
    for i, turn in enumerate(convo):
        py = stream(c, PY, {"session_id": sid_py, **turn})
        go = stream(c, GO, {"session_id": sid_go, **turn})
        check(f"lượt {i + 1}: {turn}", py, go)
    hp = c.get(f"{PY}/api/chat/sessions/{sid_py}").json()
    hg = c.get(f"{GO}/api/chat/sessions/{sid_go}").json()
    check("lịch sử phiên", hp, hg)

    errors = [
        ("ảnh không tồn tại", {"session_id": "e1", "message": "x", "image_ref": "img_000000000000000000000000"}),
        ("message rỗng", {"session_id": "e2", "message": "   "}),
        ("thiếu session", {"message": "hi"}),
        ("JSON hỏng", None),
    ]
    for name, body in errors:
        if body is None:
            rp = c.post(f"{PY}/api/chat/stream", content=b"{bad", headers={"content-type": "application/json"})
            rg = c.post(f"{GO}/api/chat/stream", content=b"{bad", headers={"content-type": "application/json"})
            check(f"lỗi: {name}", rp.status_code, rg.status_code)
            continue
        check(f"lỗi: {name}", stream(c, PY, body)["status"], stream(c, GO, body)["status"])

    # Phiên thuộc tài khoản có mật khẩu: khách khác bị 403.
    phone = "09" + "".join(random.choice("0123456789") for _ in range(8))
    reg = c.post(f"{PY}/api/auth/register", json={"name": "Chủ phiên", "phone": phone, "password": "matkhau123"})
    tok = reg.json()["token"]
    sid = f"k5-owned-{tag}"
    stream(c, GO, {"session_id": sid, "message": "hub usb-c"}, {"Authorization": f"Bearer {tok}"})
    check("phiên của tài khoản khác → 403", stream(c, PY, {"session_id": sid, "message": "hi"})["status"],
          stream(c, GO, {"session_id": sid, "message": "hi"})["status"])
    check("lịch sử phiên của tài khoản khác → 403", c.get(f"{PY}/api/chat/sessions/{sid}").status_code,
          c.get(f"{GO}/api/chat/sessions/{sid}").status_code)
    check("chủ phiên xem lịch sử (Python đọc lượt Go)",
          len(c.get(f"{PY}/api/chat/sessions/{sid}", headers={"Authorization": f"Bearer {tok}"}).json()["messages"]),
          len(c.get(f"{GO}/api/chat/sessions/{sid}", headers={"Authorization": f"Bearer {tok}"}).json()["messages"]))
    print(f"{sum(RESULTS)}/{len(RESULTS)} PASS")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
