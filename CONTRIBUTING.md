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

---

## 3. Làm việc với AI agent (Antigravity)

Repo đã tích hợp sẵn bộ cấu hình dùng chung cho **Antigravity** để agent của cả 3 thành viên bám sát kiến trúc và quy ước dự án:

- **Mở đúng thư mục workspace:** bắt buộc mở thư mục gốc `momo-ai-sales-agent` (chứa `.git`) trong Antigravity. Nếu mở thư mục cha bên ngoài, Antigravity sẽ không tự phát hiện bộ rule/skill/plugin của repo.
- **Rules tự nạp (`AGENTS.md`):** `AGENTS.md` ở gốc repo cùng `be/AGENTS.md`, `fe/AGENTS.md`, `embedder/AGENTS.md` được nạp tự động theo phạm vi thư mục.
- **22 Skills dự án (`.agents/skills/`):**
  - Backend, AI & Bảo mật (TechDesk): `implement-agent-tool`, `db-migration`, `api-sse-contract`, `rag-retrieval`, `synthetic-data`, `llm-agent-graph`, `security-and-guardrails`
  - Frontend, DevOps & Quy trình Git (TechDesk): `fe-chat-ui`, `local-dev-smoke`, `deploy-and-release`, `pr-workflow`, `review-pr`
  - Kỹ thuật & Framework mã nguồn mở (xem `.agents/SOURCES.md`): `ponytail`, `karpathy-guidelines`, `systematic-debugging`, `test-driven-development`, `verification-before-completion`, `receiving-code-review`, `frontend-design`, `shadcn`, `vercel-react-best-practices`, `supabase-postgres-best-practices`
- **Script kiểm tra nhanh tại máy:** chạy `.agents/skills/pr-workflow/scripts/check-all.ps1` (hoặc `check-all.sh`) để kiểm tra toàn bộ BE + FE trước khi mở PR, và `.agents/skills/db-migration/scripts/db-inspect.ps1` để xem dữ liệu Postgres chỉ đọc.
- **MCP Plugin (`techdesk-dev` tại `.agents/plugins/techdesk-dev/`):** tự bật **Context7** (`https://mcp.context7.com/mcp`) để tra tài liệu mới nhất của LangGraph, FastAPI, SQLAlchemy 2, Next.js 16, shadcn/Base UI. Kiểm tra trạng thái tại **Settings → Plugins** hoặc **Additional Options (`...`) → MCP Servers**.
- **Plugin Marketplace nên tự cài thêm theo đầu việc:**
  - **Gemini API** (khi làm issue `#4` Vision đọc bill, `#7` ảnh đầu vào)
  - **Chrome DevTools** (khi debug UI / SSE trên trình duyệt)
  - **Vercel** (khi làm issue `#12` deploy Frontend)
- **Nguyên tắc merge:** AI agent **không được tự merge PR** — chỉ hỗ trợ code, chạy kiểm tra và mở PR để `@duy23520375` review và bấm **Squash and merge**.
