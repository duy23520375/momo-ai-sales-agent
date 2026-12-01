"""Kịch bản upload K3: cùng file gửi cho Python và Go, so status/body (bỏ image_ref/url ngẫu nhiên),
và ảnh Go lưu phải đọc được qua Python (dùng chung UPLOAD_DIR).

Dùng: python be-go/testdata/parity/upload_scenario.py <thư-mục-be/data/test_images>
"""

from __future__ import annotations

import io
import struct
import sys
import zlib
from pathlib import Path

import httpx

PY, GO = "http://127.0.0.1:8012", "http://127.0.0.1:8002"


def png(w: int, h: int) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    raw = b"".join(b"\x00" + b"\x00" * w * 3 for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def main(samples: Path) -> int:
    sample = (samples / "desk_setup_sample.png").read_bytes()
    ok_png = png(4, 3)
    cases = {
        "png mẫu": (sample, "image/png"),
        "png nhỏ": (ok_png, "image/png"),
        "png thiếu CRC cuối (tự bù)": (ok_png[:-2], "image/png"),
        "png cắt cụt": (ok_png[:40], "image/png"),
        "khai báo jpeg cho png": (ok_png, "image/jpeg"),
        "octet-stream": (ok_png, "application/octet-stream"),
        "không phải ảnh": (b"hello world", "image/png"),
        "rỗng": (b"", "image/png"),
        "jpeg giả magic": (b"\xff\xd8\xff" + b"\x00" * 50, "image/jpeg"),
        "webp giả magic": (b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 20, "image/webp"),
        "quá 25MP": (png(5001, 5001), "image/png"),
        "quá 5MB": (b"\x89PNG\r\n\x1a\n" + b"\x00" * (5 * 1024 * 1024 + 10), "image/png"),
    }
    failed = 0
    with httpx.Client(timeout=60) as c:
        for name, (data, ctype) in cases.items():
            res = []
            for base in (PY, GO):
                r = c.post(f"{base}/api/uploads", files={"file": ("a.png", io.BytesIO(data), ctype)},
                           headers={"X-Chat-Session-Id": "k3-upload"})
                body = r.json()
                res.append((r.status_code, {k: v for k, v in body.items() if k not in {"image_ref", "url"}}, body))
            same = res[0][:2] == res[1][:2]
            failed += not same
            print(f"{'PASS' if same else 'FAIL'}  {name}  py={res[0][0]} go={res[1][0]}")
            if not same:
                print("   py:", res[0][1], "\n   go:", res[1][1])
            if same and res[1][0] == 200:
                ref = res[1][2]["image_ref"]
                a = c.get(f"{PY}/api/uploads/{ref}")
                b = c.get(f"{GO}/api/uploads/{ref}")
                good = a.status_code == b.status_code == 200 and a.content == b.content
                good = good and a.headers["content-type"] == b.headers["content-type"]
                failed += not good
                print(f"{'PASS' if good else 'FAIL'}  ảnh Go lưu đọc được ở Python ({name})")
        for ref in ("sample:desk_setup_sample.png", "sample:khong_co.png"):
            a, b = c.get(f"{PY}/api/uploads/{ref}"), c.get(f"{GO}/api/uploads/{ref}")
            good = a.status_code == b.status_code and a.content == b.content
            failed += not good
            print(f"{'PASS' if good else 'FAIL'}  GET {ref} py={a.status_code} go={b.status_code}")
    print("FAILED" if failed else "ALL PASS", failed)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
