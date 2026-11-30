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
của 17 ca, dữ liệu giả lập, `turn_id` đã chuẩn hóa. Các điểm Go **phải giữ nguyên**:

| Ca | Baseline |
| --- | --- |
| `message` > 4.000 ký tự / thiếu cả `message` lẫn `image_ref` | `422`, `detail` là **danh sách lỗi kiểu Pydantic** (`type`, `loc`, `msg`, `input`…), không phải chuỗi |
| Body chat > 64 KiB | `413`, `detail` chuỗi tiếng Việt |
| `image_ref` không tồn tại | `404` trước khi mở SSE |
| `/api/approvals`, `/api/admin/*` thiếu token | `401`, `detail` tiếng Việt |
| Upload sai định dạng | `415` |
| `GET /api/orders/{code}/payment-status` thiếu `session_id` | `422` (tham số query bắt buộc) |
| `GET /api/chat/sessions/{id}` chưa từng tồn tại | `200` (lịch sử rỗng), không phải `404` |
| CORS preflight origin hợp lệ / origin lạ | `200` / `400 "Disallowed CORS origin"` (`text/plain`) |
| SSE chat (mock) | `200 text/event-stream; charset=utf-8`; thứ tự `session → tool_start → tool_end → guardrail → message → done` |

Fixture SSE kèm `t_ms` từng frame để so độ trễ frame đầu khi có bản Go.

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
| D5 | **Go toolchain và Encore CLI chưa có trên máy** (tài liệu ghi CLI v1.58.9 lúc lập kế hoạch) | Cần cài trước K1: Go (bản ghim sau spike) + Encore CLI; quyết định cài bằng installer chính thức hay winget |

## 7. Bước tiếp theo

K1 (spike) chỉ bắt đầu khi có Go + Encore CLI: `/health` có probe DB/Embedder, một route SSE thử
(2 frame, đo frame đầu), Eino với model giả gọi 1 tool, pgx + pgvector, đo vòng reload 10 lần trên Windows.
