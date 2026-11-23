## Mô tả
<!-- Tóm tắt thay đổi và lý do -->

Closes #

## Loại thay đổi
- [ ] Tính năng mới (`feat`)
- [ ] Sửa lỗi (`fix`)
- [ ] Tài liệu / Cấu hình (`docs` / `chore`)
- [ ] Tối ưu / Kiểm thử (`refactor` / `test`)

## Cách test (lệnh đã chạy + kết quả)
```bash
# Ví dụ:
# cd be && uv run ruff check . && uv run pytest -q
# cd fe && pnpm lint && pnpm exec tsc --noEmit && pnpm build
```

## Ảnh / GIF demo (nếu có thay đổi UI hoặc luồng chat)


## Checklist
- [ ] CI (`gitleaks`, `be`, `fe`) chạy xanh đầy đủ
- [ ] Đã bổ sung unit/integration test cho logic mới
- [ ] Đã cập nhật `docs/API_CONTRACT.md` / `docs/PLAN.md` nếu đổi API hoặc schema
- [ ] Đã tạo migration Alembic (`be/alembic/versions/`) nếu thay đổi bảng DB
- [ ] Không commit `.env`, API key hoặc dữ liệu nhạy cảm
