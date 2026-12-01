# Migration Encore.go + Eino — K0 · Baseline

> Đầu ra K0 theo tài liệu bàn giao "Chuyển Backend sang Encore.go và Eino" (§02, §13).
> Chưa có dòng code Go nào; không đổi upstream, không đụng DB demo `sales`.

## 1. Mốc và môi trường

| Mục | Giá trị |
| --- | --- |
| Baseline SHA | `425fce9113d2a98d67aa51b3684a0b6890dfb2ef` (`origin/main`, sau PR #48) |
| Checkout | worktree sạch `../techdesk-k0`, nhánh `chore/migration-k0-baseline`, `git status --short` rỗng |
| Máy đo | Windows 11 Pro 10.0.26200 · Intel i5-10300H · 15,8 GB RAM |
| Docker | 28.5.1 · context `desktop-linux` |
| PostgreSQL / pgvector | 16.16 / 0.8.7 (image `pgvector/pgvector:pg16`) |
| Embedder | `intfloat/multilingual-e5-small`, 384 chiều (`/health` của `embedder` :8001) |
| Backend Python | 3.12.10 · FastAPI 0.165.0 · SQLAlchemy 2.1.9 · LangGraph 1.2.24 · Pydantic 2.14.4 · asyncpg 0.32.0 · uv 0.13.9 |
| Frontend | Node 22.23.3 · pnpm 12.21.0 · Next 16.4.6 · React 19.3.0 |
| Alembic head | `0004_perf_indexes` |
| Go / Encore CLI | **chưa cài trên máy** → chặn K1 (xem §6) |

## 2. Kiểm thử baseline (chạy trong worktree sạch)

| Lệnh | Kết quả | Thời gian |
| --- | --- | ---: |
| `uv run ruff check .` (`LLM_MODE=mock`) | All checks passed, exit 0 | — |
| `uv run pytest -q` (`LLM_MODE=mock`) | **572 passed**, exit 0 | 108,5 s |
| `pnpm exec next typegen` | OK, exit 0 | — |
| `pnpm lint` | exit 0 | — |
| `pnpm exec tsc --noEmit` | exit 0 | — |
| `node --test tests/*.test.mjs` (3 file) | **13/13 pass** | — |
| `pnpm build` | exit 0 | (cả chuỗi FE kể cả `pnpm install` 307 s) |
| Smoke `smoke.ps1 -BaseUrl http://127.0.0.1:8012` | **SMOKE PASS** (health + SSE) | — |

Smoke chạy backend Python từ worktree ở cổng **8012** (giữ 8002 cho Go), `LLM_MODE=mock`,
không có key LLM, DB **`techdesk_k0`** riêng trong container Postgres:
`alembic upgrade head` → `python -m scripts.seed` (50 sản phẩm, 20 FAQ, 124 cạnh, 8 khách,
49 đơn, 3 biên lai, 2 phiếu). DB demo `sales` giữ nguyên (50 sản phẩm trước/sau).

## 3. Danh mục thao tác HTTP

Liệt kê bằng 3 nguồn độc lập: `app.openapi()`, duyệt đệ quy `app.routes` (FastAPI 0.165 gói router
con trong `_IncludedRouter`), và bảng §05. Kết quả: **35 route thật = 35 trong OpenAPI = 35 trong §05**,
không có route ẩn khỏi OpenAPI. Ngoài ra FastAPI tự sinh `/openapi.json`, `/docs`, `/redoc`
(không thuộc hợp đồng). Middleware: `CORSMiddleware`, `DemoProtectionMiddleware`.

OpenAPI gốc: [`openapi-baseline-425fce9.json`](./openapi-baseline-425fce9.json).

| Method | Path | Trong OpenAPI | Trong tài liệu §05 |
| --- | --- | :-: | :-: |
| GET | `/api/admin/approvals` | ✓ | ✓ |
| POST | `/api/admin/approvals/{code}/approve` | ✓ | ✓ |
| GET | `/api/admin/approvals/{code}/preview-discount` | ✓ | ✓ |
| POST | `/api/admin/approvals/{code}/reject` | ✓ | ✓ |
| POST | `/api/admin/assistant` | ✓ | ✓ |
| GET | `/api/admin/auth/config` | ✓ | ✓ |
| POST | `/api/admin/auth/demo` | ✓ | ✓ |
| POST | `/api/admin/auth/login` | ✓ | ✓ |
| GET | `/api/admin/inventory` | ✓ | ✓ |
| GET | `/api/admin/me` | ✓ | ✓ |
| GET | `/api/admin/orders` | ✓ | ✓ |
| GET | `/api/admin/overview` | ✓ | ✓ |
| GET | `/api/admin/tickets` | ✓ | ✓ |
| PATCH | `/api/admin/tickets/{code}` | ✓ | ✓ |
| GET | `/api/admin/traces` | ✓ | ✓ |
| GET | `/api/approvals` | ✓ | ✓ |
| POST | `/api/approvals/{code}/approve` | ✓ | ✓ |
| POST | `/api/approvals/{code}/reject` | ✓ | ✓ |
| POST | `/api/auth/login` | ✓ | ✓ |
| GET | `/api/auth/me` | ✓ | ✓ |
| PATCH | `/api/auth/me` | ✓ | ✓ |
| GET | `/api/auth/me/orders` | ✓ | ✓ |
| POST | `/api/auth/me/password` | ✓ | ✓ |
| POST | `/api/auth/register` | ✓ | ✓ |
| GET | `/api/chat/sessions/{session_id}` | ✓ | ✓ |
| POST | `/api/chat/stream` | ✓ | ✓ |
| GET | `/api/orders/{order_code}/payment-status` | ✓ | ✓ |
| POST | `/api/orders/{order_code}/simulate-payment` | ✓ | ✓ |
| GET | `/api/products` | ✓ | ✓ |
| GET | `/api/products/compatibility` | ✓ | ✓ |
| POST | `/api/uploads` | ✓ | ✓ |
| GET | `/api/uploads/{image_ref}` | ✓ | ✓ |
| POST | `/api/webhooks/approval-decided` | ✓ | ✓ |
| POST | `/api/webhooks/sepay` | ✓ | ✓ |
| GET | `/health` | ✓ | ✓ |

## 4. Fixture tầng giao vận

[`fixtures/k0-transport-425fce9.json`](./fixtures/k0-transport-425fce9.json): status, header quan trọng và body
của **23 ca** (17 ca gốc + 6 ca biên §06), dữ liệu giả lập, `turn_id` đã chuẩn hóa. Các điểm Go **phải giữ nguyên**:

| Ca | Baseline |
| --- | --- |
| `message` > 4.000 ký tự / `session_id` > 128 / thiếu cả `message` lẫn `image_ref` | `422`, `detail` là **danh sách lỗi kiểu Pydantic** (`type`, `loc`, `msg`, `input`…), không phải chuỗi |
| Tiếng Việt UTF-8 `4.000` ký tự (`12.000` byte UTF-8) vs `4.001` ký tự | `4.000` ký tự → `200 SSE`; `4.001` ký tự → `422` (**Go phải đếm rune `utf8.RuneCountInString`, không dùng `len(s)` theo byte**) |
| Body chat > 64 KiB (kể cả chunked) | `413`, `detail` chuỗi tiếng Việt |
| Thiếu/sai `X-Demo-Access-Code` khi bật `DEMO_ACCESS_CODE` | `401`, `detail: "Vui lòng nhập mã truy cập demo hợp lệ."` |
| Vượt hạn mức `CHAT_RATE_PER_SESSION` / `CHAT_RATE_PER_IP` | `429`, `detail` tiếng Việt kèm header `Retry-After: <giây nguyên>` |
| Token khách hàng (`v2`) gọi `/api/admin/*` | `403`, `detail` tiếng Việt (chống leo thang đặc quyền sang `v2_owner`) |
| `image_ref` không tồn tại | `404` trước khi mở SSE |
| `/api/approvals`, `/api/admin/*` thiếu token | `401`, `detail` tiếng Việt |
| Upload sai định dạng | `415` |
| `GET /api/orders/{code}/payment-status` thiếu `session_id` | `422` (tham số query bắt buộc) |
| `GET /api/chat/sessions/{id}` chưa từng tồn tại | `200` (lịch sử rỗng), không phải `404` |
| CORS preflight origin hợp lệ / origin lạ | `200` / `400 "Disallowed CORS origin"` (`text/plain`) |
| SSE chat (mock) | `200 text/event-stream; charset=utf-8`; thứ tự `session → tool_start → tool_end → guardrail → message → done` |

Fixture SSE kèm `t_ms` từng frame để so độ trễ frame đầu khi có bản Go.
*(Ghi chú kỹ thuật: FastAPI sinh 2 phần tử trùng nhau trong `detail` của `ChatRequest` vì cả handler `chat_stream` và dependency `limit_chat_session` đều khai báo `req: ChatRequest`; FE chỉ kiểm `Array.isArray(detail)` và lấy `detail[0].msg`, nên Go trả 1 phần tử chuẩn trong mảng `detail` là hoàn toàn tương thích).*

## 5. Số đo có sẵn (build Docker, cùng máy)

| Kịch bản | Số đo | Nguồn |
| --- | ---: | --- |
| Sửa code `be`, build lại `be` | 7 s | đo trong phiên này, `Dockerfile` của #48 |
| `be` với `--no-cache` | 34 s | như trên |
| Sửa `embedder/Dockerfile` (thêm `ENV` đầu file), build lại `embedder` | 262 s | như trên |
| Lần build đầu sau khi đổi `Dockerfile` (cache mount còn trống) | 318 s | như trên |
| Tài liệu bàn giao: BE lạnh / Embedder lạnh / rebuild có cache / sửa 2 file app | 38,9 s / 4:02 / 4,93 s / 6,16 s | §02, chưa đo lại |

Đây là thời gian build image, không phải thời gian app sẵn sàng và không phải số của Go.
`embedder` chậm vì cache pip bị Docker Desktop dọn (giới hạn cache mount ~2,76 GiB) và ghi image
~2,8 GB mất ~92 s; chi tiết trong ghi chú cho #47/#48.

## 6. Khác biệt và quyết định cần chủ repo chốt

| # | Phát hiện | Đề xuất |
| --- | --- | --- |
| D1 | §02 nói `be/tests/test_hardening.py` chưa được track; thực tế file là `test_prod_hardening.py` và **đã** được track ở `425fce9` | Không cần xử lý; cập nhật tài liệu |
| D2 | Lỗi `422` validate trả `detail` dạng danh sách Pydantic, các lỗi nghiệp vụ trả `detail` chuỗi | Go giữ **cả hai** dạng để FE không đổi; viết helper lỗi validate riêng |
| D3 | `scripts.seed` lần đầu `httpx.ReadTimeout` (client embed chờ đọc 6 s, mỗi lô 64 đoạn passage); chạy lại thành công trong 15 s | Ghi nhận như vấn đề vận hành độc lập (§11); có thể nới timeout riêng cho seed ở PR khác |
| D4 | Lịch sử phiên chưa tồn tại trả `200` rỗng | Giữ nguyên trong Go (FE đang dựa vào) |
| D5 | **Go toolchain và Encore CLI chưa có trên máy** (tài liệu ghi CLI v1.58.9 lúc lập kế hoạch) | **Đã xử lý ở K1**: Go 1.27.4 (winget) + Encore CLI v1.58.10 (toolchain đi kèm `go1.27.3-encore`); xem [K1-spike.md](./K1-spike.md) |

## 7. Bảng mapping cấu hình môi trường (§17 · Chỉ lưu tên biến, không lưu giá trị thật)

| Nhóm | Biến môi trường cần giữ trong `be-go/` | Phân biệt Host vs Container & Quy tắc bảo mật |
| --- | --- | --- |
| DB, Embedder, FE | `DATABASE_URL`, `EMBEDDER_URL`, `EMBED_DIM`, `NEXT_PUBLIC_API_BASE_URL` | Khi `encore run` chạy trên host Windows: `DATABASE_URL` trỏ `127.0.0.1:5433/techdesk_k0` (hoặc Neon TLS `?sslmode=require`), `EMBEDDER_URL=http://127.0.0.1:8001`; trong Docker network là `db:5432` và `http://embedder:8000`. Tự chuyển `postgresql+asyncpg://` → `postgresql://` cho `pgx`. Tuyệt đối không log DSN. |
| LLM, Vision | `LLM_MODE`, `GLM_API_KEY`, `GLM_BASE_URL`, `GLM_MODEL`, `GLM_THINKING`, `GLM_VISION_MODEL`, `GLM_VISION_BACKUP_MODEL`, `GOOGLE_API_KEY`, `GEMINI_MODEL`, `LLM_TIMEOUT_SECONDS`, `VISION_TIMEOUT_SECONDS`, `LLM_MAX_RETRIES` | `LLM_MODE=mock` hoặc cả hai API key rỗng → tự chuyển sang `mock` deterministic (offline). Chỉ log cờ `configured: true/false`, không log key. |
| Identity, giới hạn | `AUTH_SECRET`, `OWNER_USERNAME`, `OWNER_NAME`, `OWNER_PASSWORD`, `ALLOW_OWNER_DEMO_LOGIN`, `DEMO_ACCESS_CODE`, `CORS_ORIGINS`, `FORWARDED_ALLOW_IPS`, `AUTH_RATE_PER_IP`, `CHAT_RATE_PER_IP`, `CHAT_RATE_PER_SESSION`, `UPLOAD_RATE_PER_IP`, `UPLOAD_RATE_PER_SESSION` | Đặt `OWNER_PASSWORD` khác rỗng tự động khóa đăng nhập demo Chủ shop kể cả khi `ALLOW_OWNER_DEMO_LOGIN=true`. Staging và production bắt buộc dùng `AUTH_SECRET` khác nhau. |
| Thanh toán, upload | `PAYMENT_WEBHOOK_API_KEY`, `APPROVAL_WEBHOOK_API_KEY`, `SHOP_NAME`, `SHOP_BANK_ID`, `SHOP_ACCOUNT_NO`, `SHOP_ACCOUNT_NAME`, `ALLOW_DEMO_VIETQR`, `ALLOW_PAYMENT_SIMULATION`, `UPLOAD_DIR` | Production giữ `ALLOW_DEMO_VIETQR=false`, `ALLOW_PAYMENT_SIMULATION=false`; không log raw/base64 biên lai. |
| Quan sát | `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` | Không ghi dữ liệu nhạy cảm/PII thô vào Encore trace hay span attributes. |

## 8. Bước tiếp theo

K1 (spike) dựng dưới `be-go/` sau khi cài Go + Encore CLI: `/health` có probe DB (`pgvector` 384d) và Embedder (`384d`), một route SSE thử ở profile spike/test (gửi các frame cách nhau có kiểm soát để đo thời điểm nhận frame đầu trước khi đóng stream), Eino với model giả gọi 1 tool qua middleware đếm/chặn tool, và đo vòng startup/reload 10 lần trên Windows.
