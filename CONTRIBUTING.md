# Hướng dẫn đóng góp & Quy trình Git (Team Workflow)

Repo sử dụng quy trình **GitHub Flow (Pull Request / PR — tương đương Merge Request trên GitLab)** để giữ nhánh `main` luôn ổn định và demo được mọi lúc.

> **Lưu ý:** Không push trực tiếp lên nhánh `main` cho các tính năng mới. Mọi thay đổi đều đi qua Pull Request và cần ít nhất **1 approval** từ `@duy23520375` cùng trạng thái CI xanh (`gitleaks`, `be`, `fe`).

---

## 1. Chuẩn bị môi trường lần đầu

```bash
git clone https://github.com/duy23520375/momo-ai-sales-agent.git
cd momo-ai-sales-agent
cp .env.example .env
```
Mở `.env` điền các API key cá nhân (`GLM_API_KEY` / `GOOGLE_API_KEY`) nếu muốn test với model thật — **không điền key mặc định thì hệ thống tự chạy ở chế độ `mock`**. Tuyệt đối không commit file `.env`.

---

## 2. Quy trình thực hiện 1 Issue → Pull Request

### Bước 1: Đồng bộ `main` mới nhất và nhận Issue
Xem danh sách đầu việc tại tab **Issues** trên GitHub, chọn 1 issue chưa có người làm và bấm **Assign yourself** (hoặc nhắn team trước khi làm).

```bash
git switch main
git pull origin main
```

### Bước 2: Tạo nhánh mới theo quy ước
Đặt tên nhánh theo dạng `<loại>/<số-issue>-<mô-tả-ngắn>`:
- `feat/12-vietqr` — Tính năng mới gắn với issue `#12`
- `fix/7-sse-newline` — Sửa lỗi gắn với issue `#7`
- `docs/16-readme` — Cập nhật tài liệu
- `chore/...` — Cấu hình CI, Docker, thư viện

```bash
git switch -c feat/12-vietqr
```

### Bước 3: Code & Commit theo Conventional Commits
Mỗi commit nên nhỏ gọn, rõ nghĩa:
- `feat(be): implement create_order_with_qr tool`
- `fix(fe): handle CRLF in SSE stream parser`
- `test(guardrails): add replay receipt test cases`
- `docs(api): document approval endpoint`

### Bước 4: Tự kiểm tra (Pre-PR Checklist)
Trước khi push, chạy lại toàn bộ lint và test cục bộ:

```bash
# Kiểm tra Backend
cd be
uv run ruff check .
uv run pytest -q

# Kiểm tra Frontend
cd ../fe
pnpm lint
pnpm exec tsc --noEmit
pnpm build
```
Nếu có thay đổi `be/app/models.py`, nhớ tạo migration Alembic trong `be/alembic/versions/` và kiểm tra lại `alembic upgrade head`. Nếu thay đổi API/SSE, cập nhật `docs/API_CONTRACT.md`.

### Bước 5: Push & Mở Pull Request
```bash
git push -u origin feat/12-vietqr
gh pr create --fill
```
Trong nội dung PR:
- Giữ dòng `Closes #<số-issue>` để GitHub tự đóng issue khi merge.
- Dán lệnh test đã chạy và ảnh/GIF demo nếu có thay đổi UI hoặc luồng chat.
- Chờ CI (`gitleaks`, `be`, `fe`) báo tích xanh ✅ và chờ `@duy23520375` review.

### Bước 6: Merge
Sau khi được Approve và CI xanh, sử dụng **Squash and merge** để lịch sử nhánh `main` sạch gọn, sau đó xóa nhánh phụ.
