---
name: deploy-and-release
description: >-
  Guides deploying TechDesk (Vercel FE, Docker BE/Embedder on HF Spaces or VPS, Neon Postgres),
  configuring production CORS/env vars, keep-alive health pings, and final contest submission
  checks (issues #12, #16, #17). Use when deploying to production or preparing contest deliverables
  (deploy Vercel, Neon Postgres, HF Spaces, CORS prod, nộp bài cuộc thi, keep-alive).
---

# Deploy Production & Checklist Nộp bài (`#12`, `#16`, `#17`)

## 1. Triển khai từng thành phần (`#12`)
Tham chiếu biến môi trường tại `.env.example` và `fe/.env.example`:
1. **Database (Neon Postgres):**
   - Tạo project Postgres trên Neon, chạy migration `alembic upgrade head` (trong `be/alembic/versions/0001_init.py` tự bật `CREATE EXTENSION IF NOT EXISTS vector`) và nạp dữ liệu bằng `python -m scripts.seed` trỏ `DATABASE_URL` về Neon (`postgresql+asyncpg://...`).
2. **Embedder 384d & Backend (`embedder/Dockerfile`, `be/Dockerfile`):**
   - Deploy lên HF Spaces (Docker) hoặc VPS với đủ biến môi trường bí mật: `DATABASE_URL`, `EMBEDDER_URL`, `EMBED_DIM=384`, `LLM_MODE=auto`, `GLM_API_KEY`, `GOOGLE_API_KEY`, `CORS_ORIGINS` (địa chỉ Vercel production), thông tin `SHOP_*`, và `LANGFUSE_*` (nếu bật `#13`).
   - Đảm bảo `GET <PROD_BE_URL>/health` trả `{"status": "ok", "db": "ok", "embedder": "ok", "llm_mode": "live"}`.
3. **Frontend (`fe/` trên Vercel):**
   - Root Directory = `fe`. Đặt `NEXT_PUBLIC_API_BASE_URL` = URL công khai của Backend rồi redeploy.
4. **Keep-alive & chống ngủ đông:**
   - Cấu hình cron ping định kỳ `GET <PROD_BE_URL>/health` (và embedder `/health` nếu tách service) để BGK mở demo không gặp cold-start quá lâu.

## 2. Checklist Nộp bài Theo Thể lệ (`#16`, `#17`)
- **Repo GitHub giữ `private` tới hết ngày `11/12/2026`** (không công khai repo trước hạn).
- **`README.md` đầy đủ & trung thực (Điều 12 & 28):** kiểm tra lại mục *"Công nghệ, thư viện và mô hình sử dụng"* khớp 100% `be/pyproject.toml`, `fe/package.json`, `embedder/requirements.txt` và nguồn dữ liệu giả lập `be/data/`.
- **Tài liệu sử dụng 1 trang A4 (`#16`):** có link demo online, 5 kịch bản bấm thử, mã đơn/SĐT giả lập và ảnh test mẫu.
- **Slide (`<= 10` trang) & Video demo (`<= 3` phút, `#17`):** upload Google Drive bật quyền **"Bất kỳ ai có link – Người xem"**, kiểm tra mở thử bằng cửa sổ ẩn danh.

## Kiểm tra
```powershell
curl.exe -s "<PROD_BE_URL>/health"
powershell -ExecutionPolicy Bypass -File .agents\skills\local-dev-smoke\scripts\smoke.ps1 -BaseUrl "<PROD_BE_URL>"
```
Xác nhận `SMOKE PASS` và mở URL Vercel trên trình duyệt test trực tiếp các kịch bản Lead → Sale → Care.
