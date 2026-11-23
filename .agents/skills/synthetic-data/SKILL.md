---
name: synthetic-data
description: >-
  Guides authoring and expanding synthetic store data for TechDesk in be/data/ (issue #8:
  products, FAQs, GraphRAG edges, customers, orders, used tx_ref receipts, and test images).
  Use when adding or editing seed datasets in be/data/ or updating be/scripts/seed.py
  (dữ liệu giả lập, thêm SKU, sửa products.json, faqs.json, edges.json, làm issue #8).
---

# Mở rộng Dữ liệu Giả lập TechDesk (`be/data/`)

## Quy tắc bắt buộc (Thể lệ Điều 12 & 28)
- **100% dữ liệu tổng hợp (synthetic) cho cửa hàng `TechDesk`** (đồ công nghệ & phụ kiện góc làm việc).
- **Thương hiệu giả lập:** đặt tên hãng hư cấu như dữ liệu mẫu trong `be/data/products.json` (`KeyFlow`, `AlumType`, `ErgoGlide`...); không dùng thương hiệu có bản quyền hay sao chép catalog thật.
- **Không dữ liệu cá nhân thật:** SĐT giả rõ ràng đúng định dạng 10 số VN (vd `0901000111`, `0902000222` trong `be/data/customers.json`), email dùng miền `@example.com`, địa chỉ giả lập.
- **Bộ ảnh test** (bill chuyển khoản hợp lệ/sai tiền/trùng `tx_ref`, ảnh góc bàn, ảnh danh sách mua): phải tự tạo giả lập, không chụp bill ngân hàng thật của cá nhân.

## Quy chuẩn định dạng khớp Guardrails & Models
Kiểm tra regex trong `be/app/guardrails/checks.py` và cột trong `be/app/models.py`:
- **SKU sản phẩm (`products.json`):** khớp `SKU_RE` (`\b[A-Z]{2,4}-\d{3}\b`), ví dụ `KB-004`, `MS-003`, `HUB-002`, `ARM-001`.
- **Mã đơn / phiếu / duyệt (`orders.json`, tickets):** khớp `CODE_RE` (`\b(?:DH|BH|AP)-\d{4,}\b`), ví dụ `DH-0001`..`DH-0005`.
- **Giá tiền:** số nguyên VND (`price`, `subtotal`, `discount`, `total`), không dùng số thập phân.
- **Kịch bản tồn kho:** luôn giữ các SKU có `stock = 0` (như `CHG-002`) và SKU tồn kho thấp (2–5 chiếc) để demo kiểm kho và gợi ý thay thế.
- **Cạnh đồ thị (`be/data/edges.json`):** mỗi SKU mới nên có ít nhất 1 cạnh `ACCESSORY_OF`, `RELATED`, `COMPATIBLE_WITH` hoặc `TROUBLESHOOTS` (FAQ dùng `dst_faq_index` 0-based khớp vị trí trong `be/data/faqs.json`).
- **Liên kết đơn cũ (`be/data/orders.json`):** dùng trường `customer_phone` trùng khớp `phone` trong `be/data/customers.json` để `be/scripts/seed.py` tự ánh xạ `customer_id`.

## Nạp dữ liệu & kiểm tra
`be/scripts/seed.py` chạy `TRUNCATE TABLE ... RESTART IDENTITY CASCADE` trước khi nạp lại toàn bộ bảng và gọi embedder (`kind="passage"`).

```bash
docker compose exec be python -m scripts.seed
```

## Kiểm tra
1. Quan sát dòng output cuối của seed khớp đúng số lượng vừa chỉnh:
   `Seeded: <N> products, <M> faqs, <K> edges, <C> customers, <O> orders`
2. Kiểm tra nhanh qua API & smoke test:
   ```powershell
   curl.exe -s "http://localhost:8000/api/products?limit=50"
   powershell -ExecutionPolicy Bypass -File .agents\skills\local-dev-smoke\scripts\smoke.ps1
   ```
3. Chạy `cd be && uv run ruff check . && uv run pytest -q` nếu có sửa `be/scripts/seed.py`.
