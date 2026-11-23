---
name: db-migration
description: >-
  Guides schema changes in SQLAlchemy models and Alembic migrations for PostgreSQL + pgvector
  in TechDesk Backend. Use when adding/altering tables, columns, indexes, or constraints
  (sửa models.py, tạo migration, alembic upgrade, thêm bảng DB).
---

# Migration Database với Alembic (`be/alembic/`)

## Quy tắc cốt lõi
- **Không sửa file migration đã merge** (ví dụ `be/alembic/versions/0001_init.py`). Mọi thay đổi schema đều tạo file migration mới.
- Toàn bộ định nghĩa bảng nằm tại `be/app/models.py` kế thừa `Base` (`be/app/db.py`).
- `be/alembic/env.py` đã import `app.models`, gắn `target_metadata = Base.metadata` và chạy async bằng `settings.database_url`.

## Quy trình từng bước

1. **Cập nhật model:** sửa hoặc thêm class trong `be/app/models.py`. Lưu ý dùng `BigInteger` cho tiền VND và `DateTime(timezone=True)` kèm `server_default=func.now()` cho mốc thời gian.
2. **Tạo file migration mới** trong `be/alembic/versions/`:
   - Cách 1 (autogenerate bên trong container khi DB đang chạy):
     ```bash
     docker compose exec be alembic revision --autogenerate -m "<mo_ta_ngan>"
     ```
     Sau đó đổi tên gọn theo thứ tự (vd `0002_<slug>.py`) và kiểm tra kỹ `revision`, `down_revision` (phải trỏ đúng revision head hiện tại, hiện là `"0001_init"`).
   - Cách 2 (viết tay theo mẫu `be/alembic/versions/0001_init.py`): đảm bảo có đủ `upgrade()` và `downgrade()`.
   - Nếu cột dùng `Vector(384)` hoặc `JSONB`, nhớ kiểm tra đã có `import pgvector.sqlalchemy` và `from sqlalchemy.dialects import postgresql`.
3. **Rebuild & chạy migration trong container:**
   ```bash
   docker compose up -d --build
   docker compose exec be alembic upgrade head
   ```
   *(Container `be` tự chạy `alembic upgrade head` lúc khởi động, nhưng nên chạy lại tường minh để xem log.)*
4. **Kiểm tra đảo chiều (round-trip) trên DB local:**
   ```bash
   docker compose exec be alembic downgrade -1
   docker compose exec be alembic upgrade head
   ```
5. **Cập nhật seed nếu có bảng/cột mới cần dữ liệu mẫu:**
   - Cập nhật `be/scripts/seed.py` (lưu ý câu `TRUNCATE TABLE ... RESTART IDENTITY CASCADE` ở đầu hàm `seed()`) và các file JSON trong `be/data/`.
   - Chạy lại: `docker compose exec be python -m scripts.seed`.

> **Cảnh báo:** `docker compose down -v` sẽ xóa toàn bộ volume Postgres (mất hết dữ liệu seed và bảng). Chỉ dừng stack bằng `docker compose down`.

## Kiểm tra
```bash
docker compose exec be alembic current
cd be && uv run ruff check . && uv run pytest -q
```
Kiểm tra danh sách bảng và số dòng thực tế (chỉ đọc) bằng [db-inspect.ps1](./scripts/db-inspect.ps1):
```powershell
powershell -ExecutionPolicy Bypass -File .agents\skills\db-migration\scripts\db-inspect.ps1
```
Đảm bảo `alembic current` hiển thị `(head)` đúng revision mới và không có lỗi lint trong `be/alembic/versions/`.
