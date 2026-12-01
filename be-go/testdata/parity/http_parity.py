"""So sánh hộp đen Python (baseline) với Go trên cùng DB test.

Dùng: python be-go/testdata/parity/http_parity.py <cases.json> [--py URL] [--go URL]

Mỗi ca: {"id", "method", "path", "headers"?, "json"?, "body"?, "ignore"?: [đường dẫn JSON],
"status_only"?: bool}. Ca có tác dụng phụ chỉ chạy trên DB test được phép reset.
So status, content-type và body JSON (bỏ các khóa động liệt kê trong "ignore" và DEFAULT_IGNORE).
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import httpx

DEFAULT_IGNORE = {"created_at", "turn_id", "reviewed_at", "token"}


def _strip(value: Any, ignore: set[str]) -> Any:
    if isinstance(value, dict):
        return {k: _strip(v, ignore) for k, v in value.items() if k not in ignore}
    if isinstance(value, list):
        return [_strip(v, ignore) for v in value]
    return value


def _call(client: httpx.Client, base: str, case: dict[str, Any]) -> tuple[int, str, Any]:
    resp = client.request(
        case.get("method", "GET"),
        base + case["path"],
        headers=case.get("headers"),
        json=case.get("json"),
        content=case.get("body"),
    )
    ctype = resp.headers.get("content-type", "").split(";")[0]
    try:
        body: Any = resp.json()
    except ValueError:
        body = resp.text
    return resp.status_code, ctype, body


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cases")
    ap.add_argument("--py", default="http://127.0.0.1:8012")
    ap.add_argument("--go", default="http://127.0.0.1:8002")
    args = ap.parse_args()
    with open(args.cases, encoding="utf-8") as fh:
        cases = json.load(fh)

    failed = 0
    with httpx.Client(timeout=30) as client:
        for case in cases:
            ignore = DEFAULT_IGNORE | set(case.get("ignore", []))
            py = _call(client, args.py, case)
            go = _call(client, args.go, case)
            same_status = py[0] == go[0] and py[1] == go[1]
            same_body = case.get("status_only") or _strip(py[2], ignore) == _strip(go[2], ignore)
            ok = same_status and same_body
            failed += not ok
            print(f"{'PASS' if ok else 'FAIL'}  {case['id']}  py={py[0]} go={go[0]}")
            if not ok:
                print("   py:", json.dumps(_strip(py[2], ignore), ensure_ascii=False)[:600])
                print("   go:", json.dumps(_strip(go[2], ignore), ensure_ascii=False)[:600])
    print(f"{len(cases) - failed}/{len(cases)} PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
