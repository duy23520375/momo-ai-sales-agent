---
name: rag-retrieval
description: >-
  Guides tuning hybrid search, 1-hop GraphRAG (kb_edges), and self-hosted 384d embeddings
  (intfloat/multilingual-e5-small) in TechDesk Backend. Use when improving product/FAQ recall,
  adjusting search_products/search_faqs, editing kb_edges, or troubleshooting embedder quality
  (sửa RAG, GraphRAG, tìm kiếm sản phẩm, kb_edges, embedder e5-small).
---

# Tìm kiếm Hybrid & GraphRAG (`be/app/rag/`)

## Kiến trúc truy xuất hiện tại
Xem triển khai tại `be/app/rag/retrieve.py` và `be/app/rag/embedder_client.py`:
1. **`search_products(session, query, category, max_price, k=5)`:**
   - **Vector search:** gọi `embed([query.strip()], kind="query")` → sắp xếp theo `Product.embedding.cosine_distance(q_vec)` (lấy tối đa `k`, áp bộ lọc `category` / `max_price`).
   - **Keyword search (`ILIKE`):** tìm theo toàn bộ `query` và tối đa 4 token dài `>= 2` trên `sku`, `name`, `category`, `brand`, `description`, `specs`.
   - **Gộp kết quả:** ưu tiên `vector_hits` trước rồi bổ sung `keyword_hits`, khử trùng theo `sku` tối đa `k` món.
   - **Mở rộng GraphRAG 1-hop:** đọc bảng `kb_edges` (`KBEdge` trong `be/app/models.py`) với `src_type == "product"` để gắn `related` (phụ kiện/sản phẩm liên quan) và `faq_ids`.
2. **`search_faqs(session, query, k=3)`:**
   - Dùng `embed([q_clean], kind="query")` tìm theo `cosine_distance`, gộp thêm `ILIKE` trên `topic`, `question`, `answer`.

## Quy tắc bắt buộc với `intfloat/multilingual-e5-small`
- Model e5 yêu cầu tiền tố `query: ` cho câu hỏi và `passage: ` cho tài liệu (`embedder/main.py` tự gắn theo trường `kind`).
- Truy vấn tìm kiếm **phải** truyền `kind="query"` (`be/app/rag/retrieve.py`).
- Đánh chỉ mục sản phẩm/FAQ khi seed dùng mặc định `kind="passage"` (`be/scripts/seed.py`).
- Số chiều vector luôn là `384` (`EMBED_DIM=384`, `Vector(384)`).

## Cấu trúc cạnh đồ thị (`be/data/edges.json`)
Mỗi cạnh là một object JSON được nạp vào `KBEdge` bởi `be/scripts/seed.py`:
- Nối sản phẩm → sản phẩm:
  `{"src_type": "product", "src_id": "KB-001", "rel": "ACCESSORY_OF", "dst_type": "product", "dst_id": "WR-001"}`
  Các nhãn `rel` đang dùng: `ACCESSORY_OF`, `RELATED`, `COMPATIBLE_WITH`, `TROUBLESHOOTS`.
- Nối sản phẩm → FAQ: dùng `dst_faq_index` (chỉ số 0-based trong `be/data/faqs.json`) thay cho `dst_id`; `seed.py` tự ánh xạ sang `FAQ.id`.

## Quy trình thay đổi & đánh giá
1. Sau mọi thay đổi về `be/data/` hoặc `embedder/`, **bắt buộc** rebuild (nếu đổi `embedder/` hoặc `be/`) và nạp lại vector:
   ```bash
   docker compose up -d --build
   docker compose exec be python -m scripts.seed
   ```
2. Kiểm tra nhanh độ liên quan bằng smoke script với nhiều câu hỏi khác nhau:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .agents\skills\local-dev-smoke\scripts\smoke.ps1 -Message "tư vấn bàn phím cơ cho macbook"
   powershell -ExecutionPolicy Bypass -File .agents\skills\local-dev-smoke\scripts\smoke.ps1 -Message "củ sạc 100w hết hàng"
   ```
3. Kiểm tra `GET http://localhost:8001/health` trả `"dim": 384` và đúng `"model"`. Khi làm issue `#13`, bổ sung bộ câu hỏi đo recall@5 để so sánh bằng số liệu.

## Kiểm tra
```bash
cd be && uv run ruff check . && uv run pytest -q
```
Đảm bảo không có lỗi `error` trong luồng SSE và `related` trả về đúng SKU từ `be/data/edges.json`.
