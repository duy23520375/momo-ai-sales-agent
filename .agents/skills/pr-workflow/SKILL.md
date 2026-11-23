---
name: pr-workflow
description: >-
  Guides the standard team GitHub Flow for TechDesk: syncing main, branching, running local CI
  checks, opening a Pull Request with Closes #N, watching CI, and handling rebases/reviews.
  Use when finishing an issue, creating a PR, or preparing code for review by @duy23520375
  (tạo PR, mở pull request, đẩy code, quy trình git, rebase main).
---

# Quy trình Commit & Mở Pull Request (`CONTRIBUTING.md`)

Tuân thủ quy trình trong `CONTRIBUTING.md`, mẫu `.github/pull_request_template.md` và 3 job trong `.github/workflows/ci.yml`.

## Quy trình từng bước

1. **Đồng bộ `main` & tạo nhánh riêng:**
   ```bash
   git switch main
   git pull origin main
   git switch -c feat/<so-issue>-<mo-ta-ngan>
   ```
   Các tiền tố nhánh chuẩn: `feat/`, `fix/`, `docs/`, `chore/`. Không commit thẳng lên `main`.

2. **Commit gọn theo Conventional Commits:**
   Ví dụ: `feat(be): implement save_customer_profile tool`, `fix(fe): handle empty artifact list`.
   Kiểm tra `git status --short` để chắc chắn không có `.env`, API key hay file tạm.

3. **Chạy đủ CI cục bộ trước khi push** (khớp `.github/workflows/ci.yml`):
   - Cách nhanh bằng script (kiểm tra luôn file `.env` lỡ stage, BE `ruff` + `pytest` và FE `next typegen` + `lint` + `tsc` + `build`):
     - **Windows (PowerShell):** [check-all.ps1](./scripts/check-all.ps1) (`powershell -ExecutionPolicy Bypass -File .agents\skills\pr-workflow\scripts\check-all.ps1`)
     - **macOS / Linux (Bash):** [check-all.sh](./scripts/check-all.sh) (`bash .agents/skills/pr-workflow/scripts/check-all.sh`)
   - Hoặc chạy lẻ từng phần:
     ```bash
     # Backend (nếu chạm be/)
     cd be
     uv run ruff check .
     uv run pytest -q

     # Frontend (nếu chạm fe/)
     cd ../fe
     pnpm exec next typegen
     pnpm lint
     pnpm exec tsc --noEmit
     pnpm build
     ```
   Nếu đổi `be/`, `embedder/` hoặc `be/data/`, chạy thêm `.agents/skills/local-dev-smoke/scripts/smoke.ps1`.

4. **Push & mở Pull Request đúng mẫu:**
   ```bash
   git push -u origin <ten-nhanh>
   gh pr create --base main --title "<loại>(<phạm vi>): <mô tả ngắn>" --body-file <file-mo-ta.md>
   ```
   Nội dung PR bám sát `.github/pull_request_template.md`:
   - Có dòng `Closes #<số-issue>` để GitHub tự đóng issue khi merge.
   - Ghi rõ lệnh test đã chạy + kết quả (và ảnh/GIF nếu sửa UI).
   - Tick checklist đồng bộ `docs/API_CONTRACT.md`, `docs/PLAN.md` và migration Alembic nếu có.

5. **Theo dõi CI trên PR:**
   ```bash
   gh pr checks <so-PR> --watch
   ```
   Cả 3 job `gitleaks`, `be`, `fe` phải báo xanh. Nếu đỏ, xem log bằng `gh run view <run-id> --log-failed`, sửa và push thêm commit lên chính nhánh PR.

6. **Xử lý review & xung đột:**
   - Sửa theo góp ý, chạy lại test cục bộ và push tiếp vào nhánh PR.
   - Nếu lệch so với `main`, cập nhật nhánh bằng:
     ```bash
     git fetch origin
     git pull --rebase origin main
     git push --force-with-lease
     ```

> **Quy tắc tuyệt đối:** Agent **không tự merge** và **không tự approve** PR. Gửi link PR để chủ repo `@duy23520375` review và bấm **Squash and merge**.

## Kiểm tra
- `gh pr checks <so-PR>` hiện cả 3 job `gitleaks`, `be`, `fe` ở trạng thái `pass`.
- `git status --short` sạch (không còn file tạm).
