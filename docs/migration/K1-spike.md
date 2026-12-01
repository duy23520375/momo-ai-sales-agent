# Migration Encore.go + Eino — K1 · Spike

> Đầu ra K1 theo tài liệu bàn giao (§03, §13, §14, §17). Spike **không** có route nghiệp vụ, không
> chuyển traffic, chỉ chạy trên DB test `techdesk_k0`. Baseline Python: [K0-baseline.md](./K0-baseline.md).

## 1. Phiên bản đã ghim

| Thành phần | Phiên bản | Ghi chú |
| --- | --- | --- |
| Go | 1.27.4 (`winget GoLang.Go`) | `go.mod` khai báo `go 1.27` để khớp toolchain của Encore |
| Encore CLI | v1.58.10 | toolchain đi kèm `go1.27.3-encore`; `go 1.27.4` trong `go.mod` làm Encore từ chối build |
| Eino | `github.com/cloudwego/eino` v0.9.23 | ReAct agent + `ToolCallMiddlewares` |
| pgx | `github.com/jackc/pgx/v5` v5.13.0 | pool riêng, không dùng `sqldb` của Encore ở vòng đầu (§03) |
| App | `be-go/`, module `techdesk.local/be-go`, service Encore `techdesk` | `encore.app` không có `id` (chạy local, không cần đăng nhập Encore Cloud) |

## 2. Những gì spike chứng minh

| Hạng mục §03/§17 | Kết quả | Bằng chứng |
| --- | --- | --- |
| `GET /health` có probe DB + Embedder | **Khớp Python**: luôn `200`, `{status: ok\|degraded, db, embedder, llm_mode}` | `techdesk/health.go`; so với fixture K0 |
| pgx + pgvector 384d | pgvector 0.8.7, cột `products.embedding` 384 chiều, ping 3 ms | `GET /api/_spike/probe` |
| Gọi Embedder 384d từ Go | embed 1 truy vấn 68 ms, kiểm số chiều/NaN/norm | `internal/retrieval` |
| Truy vấn vector bằng Go | top-3 cho "bàn phím cơ cho macbook" = `KB-001, KB-003, KB-004`, **trùng Python** trên cùng DB | probe vs script SQLAlchemy |
| SSE raw endpoint | thứ tự `session → tool_start → tool_end → guardrail → message → done` **trùng fixture Python** | `techdesk/spike.go`, `spike_test.go` |
| Flush từng frame | giãn 400 ms → frame tới client ở 348/748/1149/1550/1950/2351 ms (không gom response) | đo bằng httpx |
| Frame đầu | trung vị 3–6 ms (Python 8 ms); 348 ms chỉ ở request đầu sau khi app vừa khởi động | 8 lần × 2 kiểu kết nối |
| Ngắt kết nối giữa chừng | handler dừng ~1,6 s (ngay sau khoảng giãn đầu) thay vì chạy hết ~9 s; 27/27 request đều kết thúc, không panic | log Encore |
| Lỗi trước stream | `413` **trùng body**; ranh giới 4.000/4.001 ký tự tiếng Việt (12.000 byte) **trùng**; `422` cùng nội dung phần tử | so fixture K0 |
| Parser FE thật | `streamChat` của `fe/src/lib/sse.ts` đọc luồng Go: 3/3 PASS (frame đủ, `413` → `ApiRequestError` tiếng Việt, `422` → thông báo mặc định) | `testdata/fe_sse_parity.mjs` |
| Eino + tool + middleware | model giả gọi tool qua ReAct; middleware phát `tool_start`/`tool_end` và **chặn call thứ 7 trước khi chạy** (6 chạy, lỗi `ErrToolBudgetExceeded`) | `internal/agent/spike_test.go` |
| Tool chạy tuần tự | `ExecuteSequentially: true` | `internal/agent/spike.go` |
| Route spike tắt ở prod | `TECHDESK_PROFILE=prod` → `404` | `spike_test.go` |
| Build production | `encore build docker` → image 131 MB, chạy đọc env, `/health` ok qua `host.docker.internal` | image `techdesk-go:k1-spike` |

## 3. Số đo vòng dev (§14, cùng máy với K0)

| Kịch bản | Kết quả | Mục tiêu | Đạt |
| --- | --- | --- | :-: |
| Khởi động ấm `encore run` → `/health` status ok (10 lần, DB + Embedder đang chạy) | trung vị **2,99 s**, max **5,45 s** | p95 ≤ 60 s | ✅ |
| Sửa 1 file Go → response mới (10 lần, `encore run` watch) | trung vị **5,25 s**, max **7,06 s** | p95 ≤ 15 s | ✅ |
| Sửa `encore.app` → reload | ~4 s | — | — |
| Khởi động lần đầu (biên dịch Encore + thư viện, cache trống) | ~237 s | ghi riêng | — |
| `encore build docker` (biên dịch chéo linux/amd64) | 141 s | ghi riêng | — |

Với 10 mẫu, "p95" lấy bằng giá trị lớn nhất. Script: `testdata/bench_warm_start.ps1`; phép đo sửa file
viết marker vào `techdesk/version.go` và chờ `GET /api/_spike/version` trả marker mới.

## 4. Kiểm thử

| Lệnh | Kết quả |
| --- | --- |
| `go vet ./...`, `gofmt -l .` | sạch |
| `encore test ./...` | 5 gói có test đều `ok` (agent, config, retrieval, store, techdesk) |
| `go test -race ./internal/...` trong `golang:1.27` (Linux) | `ok`; trên Windows không chạy được vì `-race` cần cgo/gcc |
| `node be-go/testdata/fe_sse_parity.mjs <fe> http://127.0.0.1:8002` | 3/3 PASS |

## 5. Phát hiện và quyết định (chủ repo đồng ý theo đề xuất, áp dụng từ K2)

| # | Phát hiện | Đề xuất |
| --- | --- | --- |
| D6 | Python lặp **mỗi lỗi `422` 2 lần** trong `detail` (handler + dependency `limit_chat_session` cùng validate `ChatRequest`); `value_error` có thêm `ctx: {"error": {}}`. FE (`readErrorDetail`) chỉ dùng `detail` dạng chuỗi nên không bị ảnh hưởng | Go trả **một** phần tử mỗi lỗi; ghi trong fixture là khác biệt đã chấp nhận |
| D7 | **CORS do gateway Encore xử lý** trước handler; preflight luôn `204` (Python: `200 "OK"` / `400 "Disallowed CORS origin"`). Kết quả với trình duyệt tương đương | Chấp nhận khác biệt mã preflight; test FE trên staging |
| D8 | Encore coi request **không có** cookie/`Authorization` là "không credentials"; nếu không khai báo `allow_origins_without_credentials` thì **mọi origin được phép**. Bản build production sau khi khai báo cả hai danh sách: origin lạ không nhận header CORS | Bắt buộc khai báo cả `allow_origins_with_credentials` và `allow_origins_without_credentials` |
| D9 | `encore run` (dev local) **cho mọi origin** bất kể `encore.app`; chỉ bản build production áp đúng cấu hình | Kiểm CORS bằng image build, không bằng `encore run` |
| D10 | Danh sách origin của Encore nằm trong `encore.app` (cố định lúc build), không đọc `CORS_ORIGINS` khi chạy như Python | Mỗi môi trường đặt CORS qua infra config self-host; bỏ `HandleCORS` trong handler ở K2 để CORS chỉ có một nguồn (hiện không trùng `Allow-Origin` nhưng `Vary` bị lặp) |
| D11 | Header SSE thiếu `Connection: keep-alive` so với Python (Go/Encore tự quản lý header hop-by-hop với HTTP/1.1) | Chấp nhận; không ảnh hưởng `fetch()` |
| D12 | Encore ghi các response `4xx` của raw endpoint thành `ERR request failed` | Chấp nhận ở spike; cân nhắc hạ mức log hoặc lọc khi có dashboard |
| D13 | `go.mod` phải khai báo phiên bản Go ≤ toolchain của Encore (`go1.27.3-encore`) | Ghim `go 1.27`; khi nâng Encore CLI kiểm lại |

## 6. Review chéo phần Antigravity viết trước (đã sửa trong spike)

- `encore.app` có BOM UTF-8 và `go.mod` khai báo `go 1.27.4` > toolchain Encore → đã sửa.
- Thư viện đều `// indirect` vì chưa `go mod tidy`; `api/compat_http.go`, `internal/config/config.go` chưa `gofmt` → đã sửa.
- `HandleCORS` giả định handler tự trả preflight; thực tế gateway Encore trả trước (D7–D10).
- Chưa có `/health`, route SSE, Eino → đã bổ sung.
- Giữ nguyên: `config` (mặc định theo `be/app/config.py`), `store.NormalizePostgresDSN` (Neon/pooler), client Embedder, `TurnState`, `scripts/dev-go.ps1`.

## 7. Cách chạy lại

```powershell
# DB + Embedder bằng image có sẵn, Go chạy trên host ở 127.0.0.1:8002
powershell -ExecutionPolicy Bypass -File scripts\dev-go.ps1
curl.exe -s http://127.0.0.1:8002/health
curl.exe -s http://127.0.0.1:8002/api/_spike/probe
node be-go\testdata\fe_sse_parity.mjs "$PWD\fe" http://127.0.0.1:8002
powershell -ExecutionPolicy Bypass -File be-go\testdata\bench_warm_start.ps1
```

## 8. Bước tiếp theo

K2–K6 đã hoàn thành: [K2-K6-port.md](./K2-K6-port.md). Cutover và rollback: [K7-cutover-runbook.md](./K7-cutover-runbook.md).
