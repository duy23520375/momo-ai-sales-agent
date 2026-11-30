# AGENTS.md — Backend (`be/`)

- **Runtime & gói:** Python 3.12 quản lý bằng `uv` (`be/pyproject.toml`, `[tool.uv] package = false`). Cài môi trường bằng `uv sync`; thêm thư viện bằng `uv add <pkg>` và luôn commit `be/uv.lock`.
- **Lint:** chạy `uv run ruff check .` trong `be/`. Quy tắc đang bật: `E, F, I, UP, B`, giới hạn dòng **100** ký tự.
- **Cấu hình:** luôn đọc biến môi trường qua `settings` từ `be/app/config.py` (`Settings`), không gọi `os.getenv` rải rác trong `be/app/`.
- **Database:** dùng `async with SessionLocal() as session:` từ `be/app/db.py` (SQLAlchemy 2 async + `asyncpg`). Khai báo bảng trong `be/app/models.py`.
  - Đường đọc nóng (tra cứu catalog/FAQ, kiểm tra token, hồ sơ khách) dùng `ReadSessionLocal` (`AUTOCOMMIT`, bỏ `BEGIN`/`ROLLBACK`) — **tuyệt đối không ghi** qua phiên này, mọi thao tác ghi/khóa `FOR UPDATE` dùng `SessionLocal`.
  - DB production ở xa: mỗi câu SQL là một lượt đi về mạng. Ưu tiên gộp truy vấn (CTE/`UNION ALL`/subquery `json_agg`) thay vì nhiều `await session.execute` nối tiếp; xem `be/app/rag/retrieve.py`.
- **Tools AI:** mọi tool LangChain (`@tool`) phải được đăng ký trong `ALL_TOOLS` (tự sinh `TOOLS_BY_NAME`) tại `be/app/agent/tools/__init__.py`.
- **Migration Alembic:** tạo file mới trong `be/alembic/versions/` (`be/alembic/env.py` dùng async engine) và chạy bên trong container: `docker compose exec be alembic upgrade head`.
- **Kiểm thử:** đặt test tại `be/tests/` (đã cấu hình `asyncio_mode = "auto"` và `pythonpath = ["."]`), chạy `uv run pytest -q`. Test phải chạy offline với `LLM_MODE=mock`.
