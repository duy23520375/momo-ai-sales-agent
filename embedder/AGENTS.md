# AGENTS.md — Self-hosted Embedder (`embedder/`)

- **Mục đích:** service FastAPI độc lập (`embedder/main.py`, `embedder/Dockerfile`) chạy CPU bằng `sentence-transformers`, tạo vector 384 chiều cho PostgreSQL `pgvector`.
- **API:**
  - `GET /health` → `{"status": "ok", "dim": 384, "model": "..."}`
  - `POST /embed` → nhận `{"texts": ["..."], "kind": "query" | "passage"}` (1..64 chuỗi, > 64 trả HTTP `413`), tự gắn tiền tố `QUERY_PREFIX` (`"query: "`) hoặc `PASSAGE_PREFIX` (`"passage: "`) rồi chuẩn hóa L2 (`normalize_embeddings=True`).
- **Đổi model:** phải sửa đồng thời `ENV MODEL_NAME=...` trong `embedder/Dockerfile` và giá trị mặc định `MODEL_NAME` trong `embedder/main.py`.
- **Số chiều:** phải khớp `EMBED_DIM=384` (cột `Vector(384)` trong `be/app/models.py`). Nếu đổi sang số chiều khác, bắt buộc tạo migration Alembic mới.
- **Bắt buộc sau khi đổi:** chạy `docker compose up -d --build` và nạp lại vector bằng `docker compose exec be python -m scripts.seed`.
