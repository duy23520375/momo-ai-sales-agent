# Migration Encore.go + Eino — K2 → K6 · Port nghiệp vụ, đồng bộ PR #50 và đối chiếu

> Đầu ra K2–K6 theo tài liệu bàn giao (§05–§14), đã bổ sung đầy đủ cải tiến từ PR `#50` (`perf/rag-round-trips-vision-fixes`), kiểm chứng LLM live + trình duyệt và cross-review độc lập qua Claude Code. Backend Go chạy song song trên DB test `techdesk_k0`, **chưa nhận traffic thật**. Baseline Python: `425fce9` (`main`). Các quyết định D6–D13 của K1 được chủ repo đồng ý và áp dụng tại đây.

## 1. Đã port

| K | Phạm vi | Gói Go |
| --- | --- | --- |
| K2 | `GET /health`, `/api/products`, `/api/products/compatibility`; RAG đọc 1 câu SQL kết hợp (exact SKU, `vector top-k ∪ keyword top-k` thân thiện chỉ mục HNSW/IVFFlat + `json_agg(kb_edges)` giới hạn 20 cạnh, tái dùng vector khi nới danh mục, kiểm tra NaN/Inf và fallback từ khóa có cảnh báo log, RRF, FAQ) | `internal/catalog`, `internal/retrieval`, `techdesk/products.go` |
| K3 | Đăng ký/đăng nhập/hồ sơ/đổi mật khẩu/đơn của tôi; token `v2` & `v2_owner` (HMAC), scrypt; chống spam (token bucket IP/phiên, mã demo, proxy tin cậy); upload PNG/JPEG/WebP (magic bytes, MIME, giải mã đủ, 5 MiB/25 MP) | `internal/auth`, `internal/guard`, `internal/upload`, `techdesk/auth.go`, `techdesk/uploads.go` |
| K4 | Giá (VND int64, ROUND_HALF_UP, trả góp ROUND_UP), tạo đơn (khóa SKU theo thứ tự, trừ tồn, upsert khách, DH-xxxx, VietQR), webhook SePay, biên lai OCR, duyệt/từ chối phiếu (gán khoản chưa khớp, hoàn kho), thông báo chủ động, payment-status/simulate | `internal/business`, `internal/orders`, `internal/payments`, `internal/approvals`, `internal/sessions`, `techdesk/payments.go`, `techdesk/approvals.go` |
| K5 | Agent: 9 tool, bộ điều phối agent → tools → guardrail (thử lại 1 lần), khôi phục tool call dạng chữ `RecoverTextToolCalls` của GLM (ép kiểu theo schema, giữ số `0` đầu SĐT, hỗ trợ `True`/`False`), `VisionTurnHint` ngay cạnh ảnh lượt hiện tại, bảo toàn `extra_content` (`thought_signature`) cho Gemini 3.x, xác nhận chốt đơn 2 bước, ngữ cảnh đơn/hồ sơ/chiết khấu (3 mutex độc lập), GLM → Gemini → backup, MockLLM; 5 chốt Guardrails (gồm nhận diện hợp lệ phiếu `AP-xxxx` do OCR/duyệt sỉ tạo); `/api/chat/stream` (SSE + ping 15 s đồng bộ vòng đời goroutine), lịch sử phiên đầy đủ `result.NewMsgs` | `internal/agent`, `internal/guardrails`, `internal/pyre`, `techdesk/chat.go` |
| K6 | 15 API `/api/admin/*` (auth, overview, duyệt phiếu kèm ngữ cảnh, preview chiết khấu, đơn, kho, phiếu bảo hành, X-Ray traces, trợ lý số liệu); CI Go (`gofmt`, `go vet`, `go test -race`); image Docker (`profile: go`); script đối chiếu | `internal/analytics`, `techdesk/admin.go`, `.github/workflows/ci.yml`, `be-go/testdata/parity/` |

**35/35 thao tác** trong bảng inventory K0 đã có handler Go (`encore run` liệt kê route; route chưa khai báo trả `{"detail":"Not Found"}` như FastAPI). Prompt hệ thống (đồng bộ cả phần Vision góc bàn của PR `#50`), prompt OCR và JSON schema của 9 tool nằm trong `internal/agent/prompts_gen.go`.

## 2. Bằng chứng đối chiếu & kiểm chứng thực tế

### 2.1 Đối chiếu tự động (Python `:8012` ↔ Go `:8002`, cùng DB `techdesk_k0`, `LLM_MODE=mock`)

| Bộ | Kết quả | Nội dung |
| --- | --- | --- |
| `cases/k2_catalog.json` | **32/32** | products (q/limit/422), compatibility (máy/chuỗi tự do/422) — so cả body JSON |
| `rag_parity.py` (đối chiếu cả nhánh PR `#50`) | **25/25** | 19 truy vấn sản phẩm + 6 FAQ với câu SQL gộp 1 round-trip mới, khớp nguyên JSON (`related`, `faq_ids`, `specs`) |
| `cases/k3_auth.json` | **27/27** | 422/401 của register/login/me/patch/password/upload |
| `auth_scenario.py` | **17/17** | token & hash scrypt dùng chéo 2 chiều, đổi mật khẩu thu hồi token, token Chủ shop, khách gọi admin → 403 |
| `upload_scenario.py` | **ALL PASS** | 12 loại file (PNG thiếu CRC tự bù, cắt cụt, sai MIME, 25 MP, 5 MB…), ảnh Go lưu đọc được ở Python |
| `k4_scenario.py` | **54/54** | 16 ca tạo đơn, 12 ca webhook SePay (lệch tiền, trùng tx, dư, không khớp…), payment-status/simulate, 8 ca biên lai, duyệt/từ chối phiếu, webhook approval-decided |
| `chat_scenario.py` | **17/17** | 9 lượt SSE mock (văn bản, SKU, ảnh góc bàn, bill mẫu) + lịch sử + lỗi trước stream + phiên của tài khoản khác 403 |
| `checkout_scenario.py` | **9/9** | model kịch bản cố định chạy qua **graph LangGraph thật** và Runner Go: `CONFIRMATION_REQUIRED`, tạo đơn thật + thay câu trả lời, chặn chốt lặp, Guardrail retry, `QUOTE_REQUIRED`, giới hạn 6 tool |
| `admin_scenario.py` | **52/52** | 15 thao tác admin gồm traces đọc cả lượt do Go ghi |
| `fe_client_parity.mjs` | **9/9** | chạy **client thật** `fe/src/lib/auth.ts`, `admin.ts`, `sse.ts` trên Go |
| `fe_sse_parity.mjs` | **3/3** | parser SSE thật của FE |
| Golden Python → Go | **PASS** | 98 câu xác nhận chốt đơn, 18 báo giá, 37+2 ca Guardrails + tiền/SĐT, 35 câu trợ lý số liệu, token/hash, placeholder SQL RAG, khôi phục tool call GLM |

### 2.2 Kiểm chứng LLM Live (`LLM_MODE=auto`, `be-go` `:8002`)

Đã chạy thực tế trên `be-go` với khóa live GLM (`glm-5.3-flash` / Vision) và kiểm tra tương thích schema với endpoint OpenAI của Google Gemini:
- **Tư vấn văn bản 2 lượt liên tiếp cùng phiên**: `first_frame` **6.1 ms** (lượt 1) / **2.9 ms** (lượt 2), tổng **6.11 s** / **22.5 ms**, `search_products` + `guardrail.passed = true`.
- **Sản phẩm hết hàng + GraphRAG gợi ý mẫu thay thế (`CHG-002` → `CHG-003`)**: `first_frame` **3.1 ms**, tổng **5.61 s**, `guardrail.passed = true`.
- **Ảnh góc bàn dây cáp rối không kèm mô tả (`sample:desk_messy_cables.png`)**: `first_frame` **3.1–5.2 ms**, tổng **7.89–20.42 s**, tự gọi `search_products` + báo giá combo gọn dây, `guardrail.passed = true`.
- **Ảnh biên lai chuyển khoản (`sample:bill_valid_DH0005.png`)**: `first_frame` **13.6 ms**, tổng **7.07 s**, gọi `ReceiptOCRModel` + `verify_payment_receipt`, `guardrail.passed = true`.
- **Gemini OpenAI endpoint**: xác nhận Google chấp nhận nguyên vẹn JSON Schema 9 tool của `be-go` (không lỗi 400; chỉ trả 429 khi chạm ngưỡng free-tier 20 req/ngày trên `gemini-3.8-flash`; lưu ý `gemini-2.5-flash` trả 404 với tài khoản mới nên cần cấu hình `GEMINI_MODEL=gemini-3.8-flash` ở môi trường triển khai). Đã bảo toàn `extra_content` (`thought_signature`) trong `tool_calls` cho dòng Gemini 3.x.

### 2.3 Kiểm chứng trình duyệt (`fe/` `:3000` → `be-go` `:8002`)

Đã build `fe/` (`NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8002`) và kiểm tra trực tiếp trên trình duyệt ở **`1440x900`**, **`768x1024`**, **`375x812`**:
- Storefront (`/`), danh mục & tìm kiếm `KB-001` (`/san-pham`), luồng Chat SSE live (`/chat` hiển thị tiến trình tool, Co-Shopping cards, Guardrail `5/5 Đạt`) và trang Chủ shop (`/admin` đăng nhập demo, Overview KPIs, Duyệt ngoại lệ, X-Ray Traces ghi nhận lượt Go, Đơn hàng) hoạt động sạch, **0 lỗi CORS / 0 lỗi console**.

## 3. Quyết định kỹ thuật (D14–D24)

| # | Khác biệt / Quyết định | Trạng thái & Tác động |
| --- | --- | --- |
| D14 | Query string có `%` lẻ (URL sai chuẩn) bị gateway Encore chuẩn hóa | Trình duyệt luôn gửi `%25`; ca hợp lệ khớp 100% |
| D15 | **Trí nhớ Agent đọc từ `chat_messages`** (`trace.agent_messages` lưu đầy đủ `result.NewMsgs` + `trace.tool_records`), kèm bộ lọc bỏ `tool` mồ côi phòng thủ trong `preparePrompt` | Không cần bảng/migration mới; Python bỏ qua khóa thừa nên rollback an toàn |
| D16 | Call thứ 7+ trong một lượt **bị chặn trước khi chạy** (`ErrToolBudgetExceeded`) | Python chạy hết batch rồi mới chặn; đã chốt ở K1 |
| D17 | Thứ tự khóa trong object JSON động theo bảng chữ cái | FE/LLM không phụ thuộc thứ tự; các response có schema giữ giá trị y hệt |
| D18 | Nội dung lỗi 422 mô phỏng Pydantic (type/loc/msg giống; `json_invalid` chỉ báo vị trí 0) | FE chỉ đọc `detail` dạng chuỗi |
| D19 | Body JSON ngoài chat/upload giới hạn 1 MiB → 413 | FastAPI không giới hạn |
| D20 | GLM và Gemini gọi qua HTTP chuẩn OpenAI (kèm round-trip `extra_content` cho Gemini 3.x) | **Đã xác minh local với key live**; trước cutover production vẫn chạy thêm ≥ 30 lượt staging theo `K7-cutover-runbook.md` |
| D21 | WebP động (nhiều frame) → 415 | `golang.org/x/image/webp` chỉ giải mã ảnh tĩnh |
| D22 | Path sai method trả 404 thay vì 405 | Encore fallback; FE không gọi sai method |
| D23 | Không còn bước `sync_agent_memory` chạy nền sau khi duyệt phiếu | Lời nhắn chủ động đã nằm trong `chat_messages` nên lượt sau Agent và Guardrail thấy ngay |
| D24 | Đồng bộ toàn bộ cải tiến của PR `#50` sang `be-go` | **Đã hoàn tất**: RAG 1 câu SQL kết hợp (thân thiện chỉ mục vector), `RecoverTextToolCalls`, `VisionTurnHint` và prompt Vision góc bàn |

## 4. Phần còn lại dành cho bước Cutover của chủ repo (xem `K7-cutover-runbook.md`)

- Cấu hình `GEMINI_MODEL` phù hợp quota trên staging/production (ví dụ `gemini-3.8-flash` có billing thay vì `gemini-2.5-flash` đã ngừng cấp cho tài khoản mới).
- Kiểm tra trên staging qua proxy thật (Vercel → backend Go), TLS, Neon pooler (`QueryExecModeSimpleProtocol` đã tự bật khi host chứa `pooler.` (Neon `-pooler.`, Supabase `pooler.`)) và chạy ≥ 30 lượt đối chiếu theo runbook `K7` trước khi chuyển upstream.
