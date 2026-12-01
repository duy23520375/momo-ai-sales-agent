# TechDesk — Trợ lý Bán hàng AI (MoMo Tech Contest 2026)

**TechDesk AI Sales Agent** là trợ lý bán hàng thông minh cho cửa hàng đồ công nghệ & phụ kiện setup góc làm việc (phục vụ cả khách lẻ B2C lẫn khách doanh nghiệp mua sỉ B2B). Chỉ với **01 AI Sales Agent duy nhất** điều phối theo trạng thái phiên (`20% Tư vấn – 60% Chốt đơn & Đối soát – 20% Hậu mãi`), hệ thống vừa tư vấn chuẩn thông số từ GraphRAG, tính giá & trả góp 0% tại Backend, tạo mã VietQR động, soi ảnh bill chuyển khoản chống lừa đảo và chăm sóc bảo hành theo quy tắc đồng cảm trước.

Xem tài liệu thiết kế, lộ trình và quy trình làm việc đầy đủ tại [docs/PLAN.md](./docs/PLAN.md), đặc tả API tại [docs/API_CONTRACT.md](./docs/API_CONTRACT.md) và hướng dẫn dùng bộ AI agent (Antigravity) tại [CONTRIBUTING.md](./CONTRIBUTING.md#3-làm-việc-với-ai-agent-antigravity).

---

## Yêu cầu môi trường

- **Docker** & **Docker Compose** (v2+)
- **Node.js 22+** & **pnpm 10+** (cho Frontend `fe/`)
- *(Tùy chọn chạy test Python trực tiếp tại máy)* **uv** (tự động tải Python 3.12)

---

## Khởi chạy nhanh (Quickstart)

### 1. Chạy Database, Embedder 384d và Backend bằng Docker Compose

```bash
cp .env.example .env
docker compose up -d --build
```
*(Lần đầu build container `embedder` sẽ tải PyTorch CPU và model embedding 384 chiều, mất khoảng vài phút.)*

Nạp dữ liệu cửa hàng mẫu và tạo vector nhúng vào PostgreSQL:

```bash
docker compose exec be python -m scripts.seed
```

Kiểm tra nhanh trạng thái hệ thống:
```bash
curl http://localhost:8000/health
```

### 2. Chạy Frontend (Next.js)

```bash
cd fe
cp .env.example .env.local
pnpm i
pnpm dev
```

Mở trình duyệt tại **http://localhost:3000** để bắt đầu chat thử với trợ lý.

> **Chế độ Mock (không cần API key):** Khi `GLM_API_KEY` và `GOOGLE_API_KEY` trong `.env` để trống (hoặc đặt `LLM_MODE=mock`), hệ thống tự động dùng `MockLLM` để toàn đội có thể kiểm tra trọn vẹn luồng `Frontend SSE ↔ FastAPI ↔ LangGraph ↔ GraphRAG 384d ↔ Postgres ↔ Guardrails` mà không tốn quota API. Khi cần test model thật, điền key vào `.env` cục bộ (không commit `.env` lên Git).

---

## Mở demo cho ban giám khảo

Rate limit áp dụng mặc định cho chat và tải ảnh. Để mở demo bằng mã truy cập, đặt `DEMO_ACCESS_CODE` trong môi trường **Backend** và đặt `NEXT_PUBLIC_DEMO_ACCESS_REQUIRED=true` trước khi build **Frontend**. Chọn mã ngẫu nhiên gồm các ký tự ASCII in được, không có khoảng trắng, tối đa 128 ký tự. Chia sẻ mã riêng cùng đường dẫn HTTPS. Để trống `DEMO_ACCESS_CODE` và dùng cờ Frontend `false` nếu muốn mở demo tự do.

Ban giám khảo mở đường dẫn demo, nhập mã nếu giao diện yêu cầu, rồi bấm **Tiếp tục**. Mã được giữ trong phiên của tab khi tải lại trang và được xóa khi máy chủ từ chối mã. Nếu đang tải ảnh khi mã bị từ chối, nhập lại mã rồi đính kèm lại ảnh. Khi nhận thông báo gửi quá nhanh, chờ số giây hiển thị rồi thử lại.

Để thử `/admin` và các kịch bản thanh toán mẫu trên môi trường demo cục bộ, có thể đặt `ALLOW_OWNER_DEMO_LOGIN=true` và `ALLOW_PAYMENT_SIMULATION=true` (khi `OWNER_PASSWORD` để trống). Ngay khi cấu hình `OWNER_PASSWORD` khác rỗng, hệ thống tự động vô hiệu hóa đăng nhập demo Chủ shop (kể cả khi `ALLOW_OWNER_DEMO_LOGIN=true`) và thu hồi mọi token demo trước đó. Biên lai mẫu `sample:*` cũng tự động bị khóa trên chế độ live khi `ALLOW_PAYMENT_SIMULATION=false`. Trên production (Hugging Face Spaces `uid=1000` / Vercel / Neon PostgreSQL TLS `?sslmode=require`), đặt `ALLOW_OWNER_DEMO_LOGIN=false`, `ALLOW_PAYMENT_SIMULATION=false`, cấu hình `OWNER_PASSWORD`, `AUTH_SECRET`, `PAYMENT_WEBHOOK_API_KEY` và `UPLOAD_DIR=/app/.uploads`.

| Cấu hình Backend | Mặc định | Phạm vi |
| --- | ---: | --- |
| `CHAT_RATE_PER_IP` | 30 | Lượt chat trên mỗi IP |
| `CHAT_RATE_PER_SESSION` | 12 | Lượt chat trên mỗi phiên |
| `UPLOAD_RATE_PER_IP` | 20 | Lượt tải ảnh trên mỗi IP |
| `UPLOAD_RATE_PER_SESSION` | 6 | Lượt tải ảnh trên mỗi phiên khi client gửi mã phiên |

Mỗi giới hạn là số token ban đầu và số token được nạp lại mỗi phút. Khi bật mã demo, mỗi IP có thêm 10 lượt nhập thiếu hoặc sai mã mỗi phút, dùng chung cho chat và tải ảnh. Các lượt này dùng bộ đếm riêng. Bộ đếm nằm trong RAM của từng worker. Dùng một worker nếu muốn một bộ đếm chung cho bản demo.

Khi đặt Backend sau reverse proxy, đặt `FORWARDED_ALLOW_IPS` thành danh sách IP hoặc CIDR của các proxy tin cậy cung cấp IP khách qua `X-Forwarded-For`. Ví dụ, dùng `FORWARDED_ALLOW_IPS=127.0.0.1` nếu ngrok agent kết nối trực tiếp với Uvicorn qua loopback trên cùng máy. Với Docker hoặc cloud, dùng địa chỉ proxy mà Uvicorn thực sự thấy trên kết nối và chỉ tin dải mạng dành cho proxy. Để trống nếu không xác định được proxy đáng tin cậy. Khi đó rate limit dùng IP kết nối trực tiếp. [Cấu hình proxy Uvicorn](https://github.com/Kludex/uvicorn/blob/main/docs/settings.md#http)

Tin nhắn tối đa 4.000 ký tự, body chat tối đa 64 KiB và ảnh PNG/JPEG/WebP tối đa 5 MiB. [Đặc tả API](./docs/API_CONTRACT.md)

---

## Chạy kiểm thử & Lint cục bộ

### Backend (`be/`)
```bash
cd be
uv sync
uv run ruff check .
uv run pytest -q
```

### Backend Go đang di trú (`be-go/`)
```bash
cd be-go
gofmt -l .
go vet ./...
go test ./internal/... ./api/...   # không cần DB/LLM
encore test ./...                  # thêm test route Encore
```
Đối chiếu Python ↔ Go trên DB test: `be-go/testdata/parity/run_all.ps1` (xem [docs/migration/K2-K6-port.md](./docs/migration/K2-K6-port.md)).

### Frontend (`fe/`)
```bash
cd fe
pnpm lint
pnpm exec tsc --noEmit
pnpm build
```

---

## Công nghệ, thư viện và mô hình sử dụng (Khai báo theo Thể lệ)

- **Frontend:** Next.js 16.4.6 (App Router), React 19.3, TypeScript 5, Tailwind CSS 4.3 (`@tailwindcss/turbopack`, `tw-animate-css`), shadcn/ui 4 (`class-variance-authority`), Base UI (`@base-ui/react`), `lucide-react`, `motion` (MIT, hiệu ứng chuyển động storefront), `react-markdown` + `remark-gfm`, Google Fonts (`Be Vietnam Pro`, `Bricolage Grotesque`, `JetBrains Mono`), SSE (`fetch` ReadableStream).
- **Backend:** Python 3.12, FastAPI, Uvicorn (`uvicorn[standard]`), `python-multipart`, [Pillow](https://pillow.readthedocs.io/) (giải mã và kiểm tra ảnh tải lên), SQLAlchemy 2 (async), `asyncpg`, `pgvector`, Alembic, Pydantic v2 (`pydantic-settings`), `sse-starlette`, `httpx`, VietQR QuickLink, SePay Webhook (đối soát biến động số dư chuyển khoản), `ngrok` (tunnel khi test webhook cục bộ, không thuộc mã nguồn runtime).
- **Công cụ kiểm thử giao diện (dev-time, không thuộc mã nguồn runtime):** Playwright MCP (`@playwright/mcp`, Apache-2.0) điều khiển Chrome để chụp màn hình 375/768/1440 trong vòng tự review `/design-review` (`.claude/commands/design-review.md`).
- **Điều phối AI & LLM:** `LangGraph`, `langgraph-checkpoint-postgres` (`psycopg` / `psycopg-pool` cho PostgreSQL checkpointer), `langchain-core`, `langchain-openai` (kết nối `glm-5.3-flash` đa phương thức text & Vision và model vision dự phòng cấu hình qua `GLM_VISION_BACKUP_MODEL` (mặc định `glm-4.6v`, khuyến nghị `glm-5.4`) theo chuẩn OpenAI-compatible), `langchain-google-genai` (Gemini Flash fallback & Vision).
- **Backend Go đang di trú (`be-go/`, đã port K2–K6, chưa nhận traffic thật):** Go 1.27, Encore.go (Encore CLI v1.58.10, runtime `encore.dev` v1.57.13, MPL-2.0) cho API/runtime, Eino `github.com/cloudwego/eino` v0.9.23 (Apache-2.0) và `github.com/eino-contrib/jsonschema` v1.0.3 (Apache-2.0) cho kiểu message/model/tool của Agent, pgx `github.com/jackc/pgx/v5` v5.13.0 (MIT) kết nối PostgreSQL + pgvector hiện có, `github.com/dlclark/regexp2` v1.12.0 (MIT) chạy đúng cú pháp regex Python của Guardrails, `golang.org/x/text` (chuẩn hóa Unicode NFC/NFKC/NFD), `golang.org/x/crypto/scrypt` (băm mật khẩu tương thích Python) và `golang.org/x/image/webp` (giải mã WebP) — đều BSD-3-Clause. GLM/Gemini gọi qua HTTP chuẩn OpenAI-compatible, không thêm SDK. Kế hoạch, số đo và runbook: [docs/migration/](./docs/migration/).
- **Tìm kiếm & GraphRAG:** `sentence-transformers` tự host model `intfloat/multilingual-e5-small` (384 chiều, chạy CPU, kèm tiền tố `query: ` / `passage: `) + PostgreSQL 16 với `pgvector` và bảng cạnh đồ thị `kb_edges`.
- **Giám sát & Kiểm soát chất lượng:** Guardrails kiểm chứng logic/số tiền/mã đơn thuần Python, Langfuse Cloud (tùy chọn cấu hình qua `.env`).
- **Dữ liệu & Mã nguồn:** Toàn bộ mã nguồn, prompt, quy tắc kiểm duyệt và bộ dữ liệu cửa hàng (`be/data/*.json`) đều do đội tự xây mới hoàn toàn dưới dạng dữ liệu giả lập (synthetic) phục vụ demo cuộc thi.
- **Ảnh minh họa sản phẩm (`fe/public/products/`):** 50 ảnh riêng biệt tương ứng 50 SKU (`720x540` WebP), gồm 8 ảnh studio tổng hợp do đội tạo (`Synthetic Team Asset`) và 42 ảnh chụp sản phẩm giấy phép mở thương mại (`CC0`, `Public Domain`, `CC BY`, `CC BY-SA`) khai thác từ Wikimedia Commons & Openverse — kê khai chi tiết tác giả, giấy phép và liên kết gốc cho từng SKU tại [fe/public/products/CREDITS.md](./fe/public/products/CREDITS.md).
- **Ảnh mẫu Vision giả lập (`be/data/test_images/*.png`, `fe/public/samples/*.webp`):** 6 ảnh phục vụ kiểm thử và demo Vision (3 biên lai chuyển khoản, 1 bảng kê mua sỉ B2B, 2 ảnh góc bàn làm việc), do đội tự dựng hoặc sinh mới bằng AI (ảnh tổng hợp, ví dụ `desk_messy_cables.png`), không chứa dữ liệu cá nhân, giao dịch thật hay nhãn hiệu của bên thứ ba. `fe/public/samples/` chỉ là bản nén WebP của 3 ảnh trong số đó để hiển thị trên trang chủ. Kịch bản và kết quả kỳ vọng từng ảnh: [be/data/test_images/README.md](./be/data/test_images/README.md).
- **Tài sản Agent Skills mã nguồn mở (phục vụ quy trình dev, không nằm trong mã nguồn/dữ liệu chạy runtime):** Bộ 23 skill dev-time lưu tại `.agents/skills/` (chi tiết phiên bản & nguồn tại [.agents/SOURCES.md](./.agents/SOURCES.md)) tham chiếu từ các kho mở: `DietrichGebert/ponytail` (MIT), `multica-ai/andrej-karpathy-skills` (kho công khai), `obra/superpowers` (MIT), `anthropics/skills` (`frontend-design`, Apache-2.0), `shadcn-ui/ui` (MIT), `vercel-labs/agent-skills` (MIT), `emilkowalski/skills` (MIT), `nextlevelbuilder/ui-ux-pro-max-skill` (MIT), `MengTo/Skills` (MIT) và `supabase/agent-skills` (MIT).
