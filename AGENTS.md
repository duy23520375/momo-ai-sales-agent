# AGENTS.md — Hướng dẫn cho AI Coding Agent (TechDesk)

## 1. Dự án
- **TechDesk AI Sales Agent** (MoMo Tech Contest 2026): trợ lý bán hàng cho cửa hàng đồ công nghệ & phụ kiện setup góc làm việc (B2C + B2B).
- Một AI Sales Agent duy nhất điều phối bằng **CloudWeGo Eino** trên **Encore.go** xuyên suốt **`20% Lead – 60% Sale – 20% Care`**.
- Tài liệu nguồn chân lý: [docs/PLAN.md](./docs/PLAN.md) (kiến trúc, nghiệp vụ, backlog `#1`–`#17`) và [docs/API_CONTRACT.md](./docs/API_CONTRACT.md) (REST, SSE, artifacts).

## 2. Bản đồ repo
- `be/` — Backend Go (`Encore.go` + `CloudWeGo Eino`, Go 1.27):
  - `be/techdesk/` (khởi tạo service, dependency wiring, auto-migrate `EnsureSchema`) & `be/api/` (HTTP endpoints & SSE stream trên cổng mặc định `:4000`)
  - `be/internal/agent/` (graph/loop, LLM/mock, prompt, state, tool handlers) & `be/internal/guardrails/` (4 chốt kiểm duyệt thuần Go + `regexp2`)
  - `be/internal/{analytics,approvals,auth,business,catalog,config,guard,migrate,orders,payments,retrieval,seed,sessions,store,upload}/`
  - `be/cmd/seed/` (lệnh nạp dữ liệu cửa hàng), `be/data/` (dữ liệu tổng hợp JSON & ảnh mẫu), `be/testdata/` (benchmark & client parity)
- `fe/` — Frontend Next.js 16 + React 19 + Tailwind CSS + shadcn/ui (Base UI, `pnpm`, cổng `:3000`).
- `embedder/` — Service tự host `intfloat/multilingual-e5-small` (384 chiều, CPU, tiền tố `query: ` / `passage: `).
- `docker-compose.yml` — Cổng local mặc định: `db` (`5433`), `embedder` (`8001`); `be` chạy trực tiếp bằng `cd be && encore run` (`4000`, hoặc `--profile prod`), `fe` chạy riêng ở `3000` bằng `pnpm dev`.

## 3. Lệnh chuẩn
```bash
# 1. Khởi chạy Database & Embedder nền (Docker)
docker compose up -d --build
cd be && go run ./cmd/seed
cd be && encore run
curl.exe -s http://localhost:4000/health

# 2. Kiểm tra Backend (chạy trong thư mục be/)
gofmt -l .
go vet ./...
go test ./...
encore test ./...

# 3. Kiểm tra Frontend (chạy trong thư mục fe/)
node --test tests/*.test.mjs
pnpm exec next typegen
pnpm lint
pnpm exec tsc --noEmit
pnpm build
```
Để kiểm tra nhanh E2E (`health` + SSE chat), dùng skill `local-dev-smoke` và script `.agents/skills/local-dev-smoke/scripts/smoke.ps1` (mặc định `http://localhost:4000`).

## 4. Kỷ luật code & Luật bắt buộc

**4 nguyên tắc làm việc cốt lõi:**
- Đọc kỹ code và module có sẵn trước khi sửa; làm rõ điểm mơ hồ trước khi đoán.
- Giữ thay đổi tối giản, đúng phạm vi issue, ưu tiên dùng lại helper/thư viện sẵn có (xem `ponytail` & `karpathy-guidelines`).
- Với logic mới hoặc bug: viết test tái hiện trước khi sửa và truy nguyên nhân gốc từ log thật (`test-driven-development`, `systematic-debugging`).
- Luôn chạy kiểm tra và xác nhận kết quả thực tế trước khi báo hoàn thành (`verification-before-completion`).

1. **Thể lệ cuộc thi (Điều 12 & 28):** toàn bộ code sản phẩm, prompt và dữ liệu phải do đội tự viết mới; không sao chép code/dữ liệu từ dự án khác hay nguồn có bản quyền; dữ liệu là giả lập (synthetic); mọi thư viện/model hoặc tài sản mở (kể cả skill phát triển) phải khai báo rõ vào mục *"Công nghệ, thư viện và mô hình sử dụng"* trong `README.md`.
2. **Không commit bí mật:** API key chỉ đặt trong `.env` (đã gitignore); không in key ra log hay phản hồi.
3. **Không push thẳng `main`:** đặt nhánh `<loại>/<số-issue>-<mô-tả>` (vd `feat/2-customer-profile`), PR ghi `Closes #N`. **Chỉ chủ repo `@duy23520375` được merge**; agent tuyệt đối không tự merge hay approve PR.
4. **Tiền tệ là số nguyên VND:** giá, tồn kho, chiết khấu và trả góp luôn tính ở Backend (`be/internal/business/pricing.go`), LLM không tự cộng/chia. Guardrails kiểm tra số tiền, SKU và mã `DH-`/`BH-`/`AP-` phải xuất phát từ output tool.
5. **Chuẩn trả về của tool:** mọi tool trả JSON/`map[string]any` có khóa `"ok"`. Khi lỗi trả `{"ok": false, "error": "<MÃ_LỖI>", "message": "<tiếng Việt>"}`, không để panic hay error thoát ra ngoài vòng điều phối Agent.
6. **Đồng bộ hợp đồng API:** mọi thay đổi endpoint, SSE event hoặc artifact phải cập nhật đồng thời `docs/API_CONTRACT.md` và `fe/src/lib/types.ts` trong cùng PR.
7. **Migration DB:** mọi thay đổi bảng/cột/index đều cập nhật DDL idempotent trong `be/internal/migrate/migrate.go` (`EnsureSchema` chạy tự động khi khởi động) cùng test trong `be/internal/migrate/migrate_test.go`.
8. **Embedder & dữ liệu:** đổi model embedder hoặc sửa `be/data/` bắt buộc chạy lại `cd be && go run ./cmd/seed`. Model `e5` yêu cầu tiền tố `query: ` / `passage: ` (đã tách bằng tham số `kind`).
9. **Test offline & deterministic:** toàn bộ test trong `be/` (`go test ./...` / `encore test ./...`) phải chạy xanh với `LLM_MODE=mock`, không gọi mạng hay LLM thật.
10. **Style & ngôn ngữ:** mã Go tuân thủ chuẩn `gofmt`; toàn bộ nội dung giao diện và thông báo cho khách dùng tiếng Việt tự nhiên.
11. **Next.js 16:** đọc `fe/AGENTS.md` trước khi viết hoặc sửa code trong `fe/`.
12. **Tự xem giao diện trước khi báo xong:** sau khi tạo hoặc sửa bất kỳ trang/component giao diện nào, chạy ít nhất 1 vòng quy trình trong `.claude/commands/design-review.md` (lệnh `/design-review`: chụp màn hình 375/768/1440 bằng Playwright, tự review, sửa). Không báo "đã xong" khi chưa tự xem ảnh chụp. Ảnh lưu ở `screenshots/` (đã gitignore).

## 5. Skills dự án (`.agents/skills/` — 35 skills)

### A. 12 Skills chuyên biệt TechDesk
| Skill | Dùng khi... |
| :--- | :--- |
| `implement-agent-tool` | Hiện thực các tool nghiệp vụ còn stub (issues `#2`–`#6`) |
| `db-migration` | Sửa `be/app/models.py`, tạo và chạy migration Alembic |
| `api-sse-contract` | Thêm/sửa endpoint, SSE event hoặc loại `artifact` mới |
| `fe-chat-ui` | Làm giao diện chat, thẻ artifact, upload ảnh, nút kịch bản nhanh |
| `rag-retrieval` | Tinh chỉnh tìm kiếm hybrid, GraphRAG 1-hop `kb_edges` hoặc embedder |
| `synthetic-data` | Mở rộng bộ dữ liệu giả lập `be/data/` (issue `#8`) |
| `local-dev-smoke` | Khởi chạy Docker, re-seed, smoke test E2E và xử lý lỗi môi trường |
| `pr-workflow` | Chuẩn bị commit, chạy CI local và mở Pull Request đúng chuẩn |
| `review-pr` | Review PR của đồng đội cho chủ repo `@duy23520375` |
| `llm-agent-graph` | Chỉnh LangGraph, prompt, GLM/Gemini fallback, checkpointer, Langfuse (`#1`, `#7`, `#9`, `#13`) |
| `security-and-guardrails` | Kiểm soát upload ảnh, xác thực SĐT, chống trùng `tx_ref`, CORS, rate-limit |
| `deploy-and-release` | Deploy Vercel / Docker / Neon Postgres, keep-alive và checklist nộp bài |

### B. 23 Skills mã nguồn mở tuyển chọn (chi tiết nguồn tại `.agents/SOURCES.md`)
| Skill | Dùng khi... |
| :--- | :--- |
| `ponytail` | Giữ thiết kế tối giản YAGNI, ưu tiên standard library và tính năng sẵn có |
| `karpathy-guidelines` | Tránh giả định ngầm, sửa gọn đúng phạm vi, bám tiêu chí xác minh |
| `systematic-debugging` | Truy nguyên nhân gốc theo từng tầng trước khi sửa bug |
| `test-driven-development` | Viết test thất bại trước khi cài đặt logic mới hoặc sửa lỗi |
| `verification-before-completion` | Chạy lại kiểm chứng thực tế trước khi kết luận xong |
| `receiving-code-review` | Xử lý góp ý review PR có chọn lọc và kiểm chứng kỹ thuật |
| `frontend-design` | Thiết kế giao diện có chủ đích, tránh bố cục rập khuôn |
| `shadcn` | Thêm hoặc tùy biến component `shadcn/ui` (Base UI) đúng chuẩn |
| `vercel-react-best-practices` | Tối ưu render, bundle và pattern React/Next.js |
| `supabase-postgres-best-practices` | Thiết kế index, truy vấn, lock `FOR UPDATE` và hiệu năng Postgres |
| `emil-design-eng` | Đánh bóng tương tác UI: press/hover, easing, popover origin, clip-path |
| `animate` | Dựng một animation mới đúng chuẩn (gate → công cụ → easing → reduced-motion) |
| `choreograph` | Điều phối hero entrance, stagger danh sách, crossfade nhiều phần tử |
| `animation-performance` | Sửa animation giật/rớt khung hình, chọn CSS vs Motion |
| `web-design-guidelines` | Review UI theo checklist a11y/focus/form/animation của Vercel |
| `ui-ux-pro-max` | Chọn style/bảng màu/font/quy tắc UX từ kho dữ liệu offline (đọc `data/*.csv`) |
| `gradient-border-flashlight` | Đèn pin theo con trỏ rọi viền cả nhóm thẻ (`useFlashlight` trong `fe/src/components/store/effects.tsx`) |
| `css-border-gradient` | Viền gradient tinh tế cho thẻ, panel, nút (`.edge-glow`) |
| `framed-tech-dark-border-gradient` | Hệ khung kỹ thuật tối với viền gradient và nhãn mono |
| `ambient-section-particles` | Lớp hạt sáng trong một section (`ParticleField`) |
| `scroll-scrubbed-word-reveal` | Chữ hiện dần theo cuộn (`ScrollWordReveal`) |
| `marquee-loop` | Băng chạy vô tận liền mạch |
| `mesh-gradient-dark-blue-clean` | Nền mesh/aurora tối cho hero và khối nổi bật |

## 6. MCP Servers & Kiểm tra DB
- **`context7` (Plugin `techdesk-dev`):** tra tài liệu mới nhất của LangGraph, FastAPI, SQLAlchemy 2, Next.js 16, shadcn/Base UI — ưu tiên tra thay vì đoán theo trí nhớ.
- **Kiểm tra DB local (chỉ đọc):** chạy `.agents/skills/db-migration/scripts/db-inspect.ps1` để xem các bảng và số dòng hiện tại qua `psql`.

## 7. Lưu ý Windows (PowerShell 5.1)
- Luôn dùng `curl.exe` thay vì `curl` (PowerShell gắn `curl` thành alias của `Invoke-WebRequest`).
- Trên Windows ưu tiên dùng script `.ps1` (ví dụ `.agents/skills/local-dev-smoke/scripts/smoke.ps1`).
