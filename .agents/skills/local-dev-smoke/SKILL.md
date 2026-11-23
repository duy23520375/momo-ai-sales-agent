---
name: local-dev-smoke
description: >-
  Starts the local Docker Compose stack (Postgres pgvector, 384d embedder, FastAPI backend),
  seeds data, runs the E2E health + SSE smoke test, and troubleshoots common local env issues.
  Use when running locally, verifying after pull/build, or debugging Docker/embedder/BE startup
  (chạy local, smoke test, khởi động docker, lỗi cổng, kiểm tra health và SSE).
---

# Khởi chạy Local & Smoke Test E2E

## Khởi chạy tiêu chuẩn
Xem cấu hình các service trong `docker-compose.yml` (`db` cổng `5433`, `embedder` cổng `8001`, `be` cổng `8000`):

1. Đảm bảo đã có `.env` ở gốc repo (copy từ `.env.example`, không commit `.env`).
2. Build & chạy các container:
   ```bash
   docker compose up -d --build
   docker compose ps
   ```
   Đợi `db` và `embedder` chuyển trạng thái `healthy` (service `embedder` có `start_period: 60s` để nạp model CPU).
3. Nạp dữ liệu mẫu & tạo vector 384d (bắt buộc lần đầu, sau khi xóa volume, hoặc sau khi đổi `embedder/` hay `be/data/`):
   ```bash
   docker compose exec be python -m scripts.seed
   ```
4. Chạy smoke test kiểm tra `/health` (`be/app/api/health.py`) và luồng SSE `POST /api/chat/stream`:
   - **Windows (PowerShell):** chạy [smoke.ps1](./scripts/smoke.ps1):
     ```powershell
     powershell -ExecutionPolicy Bypass -File .agents\skills\local-dev-smoke\scripts\smoke.ps1
     ```
     Có thể truyền câu hỏi tùy chọn: `-Message "báo giá 2 hub USB-C"`.
   - **macOS / Linux (Bash):** chạy [smoke.sh](./scripts/smoke.sh):
     ```bash
     bash .agents/skills/local-dev-smoke/scripts/smoke.sh
     ```

## Xử lý sự cố thường gặp
- **Code mới nhưng container chạy bản cũ:** `be` copy code vào image lúc build (không mount volume), nên sau `git pull` hoặc sửa `be/`/`embedder/` phải chạy `docker compose up -d --build`.
- **Trùng cổng `5433`, `8000` hoặc `8001`:** kiểm tra process đang chiếm cổng trên máy và tắt dịch vụ xung đột trước khi chạy `docker compose up`.
- **`/health` trả `"status": "degraded"`:** xem log để biết `db` hay `embedder` lỗi:
  ```bash
  docker compose logs be --tail 50
  docker compose logs embedder --tail 50
  ```
- **Tìm kiếm sản phẩm trả kết quả lạ sau khi kéo code đổi embedder:** vector cũ trong DB không tương thích với model mới — chạy lại `docker compose up -d --build` rồi `docker compose exec be python -m scripts.seed`.
- **Kiểm tra dữ liệu DB sau khi seed (chỉ đọc):** chạy `.agents/skills/db-migration/scripts/db-inspect.ps1` để xem số dòng các bảng (`products`, `faqs`, `kb_edges`, `orders`...).
- **Dừng stack an toàn:** dùng `docker compose down` (tránh `-v` nếu muốn giữ dữ liệu Postgres).

## Kiểm tra
Script smoke in `SMOKE PASS` kèm `status: ok`, `embedder: ok` và danh sách SKU trả về từ luồng SSE mà không có `event: error`.
