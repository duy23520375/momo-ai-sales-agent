---
name: review-pr
description: >-
  Performs an independent Pull Request review for repo owner @duy23520375: inspects diff,
  checks CI, verifies against linked issue acceptance criteria and AGENTS.md rules, runs local
  checks/smoke, and formats actionable Vietnamese feedback. Use when asked to review a PR
  (review PR, kiểm tra PR, duyệt code đồng đội).
---

# Review Pull Request (Dành cho chủ repo `@duy23520375`)

## Quy trình kiểm tra

1. **Đọc ngữ cảnh PR & Issue liên quan:**
   ```bash
   gh pr view <so-PR>
   gh pr checks <so-PR>
   gh pr diff <so-PR>
   ```
   Nếu PR có `Closes #N`, chạy `gh issue view <N>` để đối chiếu toàn bộ yêu cầu hoàn thành.

2. **Checkout & chạy kiểm tra thực tế tại máy:**
   ```bash
   gh pr checkout <so-PR>
   ```
   - Chạy kiểm tra tương ứng vùng thay đổi:
     - `be/`: `uv run ruff check .` và `uv run pytest -q`.
     - `fe/`: `pnpm exec next typegen`, `pnpm lint`, `pnpm exec tsc --noEmit`, `pnpm build`.
   - Nếu PR chạm `be/`, `embedder/` hoặc `be/data/`: chạy `docker compose up -d --build`, `docker compose exec be python -m scripts.seed` (nếu cần), rồi chạy `.agents/skills/local-dev-smoke/scripts/smoke.ps1`.

3. **Checklist soát lỗi theo `AGENTS.md`:**
   - **Đúng yêu cầu Issue:** đã đủ acceptance criteria chưa, có sót edge case không?
   - **Bảo mật & Thể lệ:** không lộ API key/secret/`.env`; không copy code/dữ liệu từ ngoài; thư viện/model mới đã khai báo vào `README.md` chưa?
   - **Tiền tệ & Guardrails:** giá/chiết khấu/trả góp tính bằng Backend (`Decimal`/int VND), mã `DH-`/`BH-`/`AP-` xuất phát từ DB/tool, tool trả đúng chuẩn `ok` và không nuốt/lọt lỗi?
   - **Migration & Contract:** sửa `be/app/models.py` có kèm migration mới (không sửa `be/alembic/versions/0001_init.py`); đổi API/SSE/artifact có cập nhật đồng bộ `docs/API_CONTRACT.md` và `fe/src/lib/types.ts`?
   - **Test:** có unit/integration test mới chạy offline với `LLM_MODE=mock` không?
   - **CI:** cả 3 check `gitleaks`, `be`, `fe` đều `pass`.

4. **Xuất báo cáo review bằng tiếng Việt:**
   Phân nhóm rõ 3 mức, luôn gắn tham chiếu `file:line`:
   - **Blocking** *(bắt buộc sửa trước khi merge)*
   - **Nên sửa** *(cải thiện độ bền/rõ ràng)*
   - **Gợi ý** *(tùy chọn)*

5. **Gửi review trên GitHub (chỉ khi chủ repo yêu cầu):**
   ```bash
   gh pr review <so-PR> --approve -b "..."
   # hoặc --request-changes / --comment
   ```

> **Quy tắc tuyệt đối:** Agent **không tự merge PR** (`gh pr merge` bị cấm trừ khi chủ repo ra lệnh trực tiếp). Chủ repo tự bấm **Squash and merge** trên GitHub sau khi duyệt.

## Kiểm tra
Quay lại nhánh làm việc trước đó (`git switch main`) sau khi checkout kiểm tra xong để giữ máy sạch.
