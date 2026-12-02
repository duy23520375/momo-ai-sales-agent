# KẾ HOẠCH TỔNG THỂ DỰ ÁN — TECHDESK AI SALES AGENT

> Tài liệu chuẩn hóa định hướng sản phẩm, kiến trúc kỹ thuật, dữ liệu, lộ trình và quy trình làm việc nhóm trên GitHub cho **MoMo Tech Contest 2026**.

---

## 1. Bối cảnh cuộc thi

- **Cuộc thi:** MoMo Tech Contest 2026 — Chuỗi sự kiện *MoMo TechDay 2026*
- **Chủ đề chung:** *Imagine the Future Workspace (Human Centered. AI Powered)*
- **Hướng đề tài lựa chọn:** **Trợ lý Bán hàng** *(kết hợp chạm nhánh **Chống lừa đảo** thông qua đối soát & phát hiện biên lai chuyển khoản giả)*
- **Các mốc thời gian bắt buộc:**
  - Hạn chót nộp bài vòng sơ loại: **`23:59:59 ngày 03/12/2026`**
  - Duy trì sản phẩm chạy trực tuyến cho Ban Giám Khảo dùng thử: đến hết ngày **`11/12/2026`** (Chung kết trực tiếp tại TP. Hồ Chí Minh)
- **3 Tiêu chí chấm điểm chính:**
  1. **Sáng tạo:** Cách tiếp cận AI lấy con người làm trung tâm, giải quyết vấn đề thực tiễn rõ ràng.
  2. **Chất lượng & mức độ hoàn thiện:** Sản phẩm chạy thật trực tuyến (không phải mockup hay chạy local), giao diện mượt, AI là lõi giá trị chính.
  3. **Tiềm năng tác động:** Khả năng ứng dụng thực tế và mở rộng cho hộ kinh doanh / doanh nghiệp vừa và nhỏ.

---

## 2. Bài toán & Phạm vi sản phẩm

### Ngành hàng mẫu: **Shop Đồ Công Nghệ & Phụ Kiện Setup Góc Làm Việc (`TechDesk`)**
Bán các thiết bị thực tiễn như bàn phím cơ, chuột công thái học, hub Type-C, sạc GaN, tai nghe chống ồn, đèn màn hình, kê tay, giá đỡ laptop — phục vụ đồng thời **khách mua lẻ (B2C)** và **khách doanh nghiệp mua sỉ setup văn phòng (B2B)**.

### Kiến trúc Agent cốt lõi: **01 AI Sales Agent duy nhất (20% Lead – 60% Sale – 20% Care)**
Thay vì tách nhiều bot rời dễ lỗi chuyển ca, đội xây dựng **01 Agent điều phối theo trạng thái phiên** với 3 mảng năng lực:

- **20% Tư vấn & Khai thác nhu cầu (Lead):**
  - Nguyên tắc **Đáp trước – Hỏi sau**: trả lời thẳng câu hỏi khách trước rồi mới hỏi gọn thiết bị đang dùng (Mac/Windows) và ngân sách.
  - Đề xuất combo tương thích; không xả bảng giá khi khách chưa hỏi.
  - Nhận diện khách quen quay lại để bỏ qua khảo sát lặp; tự động bắt sóng khách công ty đặt sỉ số lượng lớn (`Hot B2B`).
- **60% Bán hàng, Trả góp & Đối soát Thanh toán (Sale — Trọng tâm):**
  - Tư vấn thông số kỹ thuật bám sát 100% dữ liệu cửa hàng (không bịa tính năng hay cổng kết nối).
  - Hỗ trợ đa phương thức (Vision): nhận ảnh góc bàn làm việc để gợi ý phụ kiện hoặc ảnh danh sách mua hàng để lên giỏ nhanh.
  - Tính tổng tiền, chiết khấu sỉ và **lịch trả góp 0% (3 hoặc 6 tháng)** hoàn toàn bằng code Backend (`Decimal`).
  - Xác nhận lại toàn bộ đơn hàng ở một lượt riêng trước khi ghi DB; sinh mã **VietQR động** đúng số tiền & mã đơn; gợi ý 1–2 phụ kiện bán kèm từ đồ thị `kb_edges`.
  - **Soi & Chống Bill Chuyển Khoản Giả:** Đọc ảnh biên lai chuyển khoản khách gửi, đối chiếu số tiền/nội dung đơn, phát hiện mã giao dịch (`tx_ref`) trùng lặp hoặc dấu hiệu ảnh bất thường; các ca vượt quyền (xin giảm sỉ sâu >10%, bill nghi vấn) đẩy sang trạng thái *Chờ chủ shop duyệt*.
- **20% Bảo hành & Chăm sóc sau bán (Care):**
  - Luật **Đồng cảm trước (Empathy-first)** ngay câu mở đầu khi khách báo lỗi, hỏng hoặc giao thiếu.
  - Xác thực `Mã đơn + Số điện thoại` trước khi trả chi tiết đơn và hạn bảo hành.
  - Hướng dẫn tự xử lý lỗi cơ bản theo FAQ trước; nếu chưa khắc phục được mới tạo hoặc gộp tiếp vào phiếu bảo hành (`BH-...`), hoặc tạo yêu cầu đổi mới/hoàn tiền chờ chủ shop duyệt (`AP-...`).

---

## 3. Phạm vi triển khai (2 giai đoạn) & Ngoài phạm vi

| Giai đoạn | Phạm vi |
| :--- | :--- |
| **Phase 1 — Core MVP *(Ưu tiên số 1)*** | Hoàn chỉnh trọn vẹn **AI Sales Agent** + Giao diện web Next.js (`/` storefront, `/san-pham` Co-Shopping & Device Lens, `ChatPanel` / `/chat` kèm thẻ sản phẩm, báo giá trả góp 0%, VietQR, upload ảnh) và bộ kịch bản thử nhanh cho BGK. |
| **Phase 2 — Mở rộng *(Hoàn thiện vận hành)*** | Bổ sung **Store Autopilot** (tự chuyển kệ hàng, khay giá sỉ & trạm đơn hàng `/tai-khoan` theo thời gian thực), **Bàn điều hành Chủ shop `/admin`** (phê duyệt HITL `AP-xxxx`, X-Ray 5 Khiên Guardrails, nhật ký Tool/Trace & Xem Đôi Khách ↔ Chủ shop). |
| **Ngoài phạm vi (Out of Scope)** | Không tách 3 con bot rời (Lead/Sale/Care độc lập); không làm Owner Copilot riêng biệt tách khỏi `/admin`; không tự host LLM nặng bằng GPU; không tích hợp cổng thanh toán ngân hàng thật (dùng VietQR QuickLink + SePay webhook / đối soát ảnh biên lai). |

---

## 4. Kiến trúc hệ thống

```mermaid
flowchart LR
    FE["Next.js 16 UI<br/>(Storefront + Chat + Autopilot + Admin)"] -->|POST /api/chat/stream<br/>SSE| BE["Encore.go Backend (Go 1.27)"]
    BE --> EINO["CloudWeGo Eino Orchestrator<br/>(Session State + Tool Recovery)"]
    EINO --> LLM["GLM-5.3-Flash (Primary + Vision)<br/>→ Fallback: Gemini 2.5 Flash (+Vision)"]
    EINO --> TOOLS["9 Business Tools"]
    TOOLS --> RAG["Lightweight GraphRAG<br/>(Vector + ILIKE + 1-hop kb_edges)"]
    RAG --> EMB["Self-hosted Embedder<br/>(multilingual-e5-small 384d CPU)"]
    RAG --> PG[("PostgreSQL 16 + pgvector")]
    TOOLS --> PG
    EINO --> GUARD["5 Guardrails<br/>(Pure Go + regexp2 Checks)"]
    GUARD -->|Fail & retry < 1| EINO
    GUARD -->|Pass| BE
    EINO -.->|Optional Trace| LF["Langfuse Cloud"]
```

---

## 5. Tech Stack thống nhất

| Thành phần | Công nghệ lựa chọn | Vai trò |
| :--- | :--- | :--- |
| **Frontend (`fe/`)** | Next.js 16.4 (App Router, React 19, TypeScript) · Tailwind CSS 4 · shadcn/ui (Base UI) · SSE (`fetch` stream) | Storefront Co-Shopping, DeviceLens, ShortlistDrawer, Store Autopilot, Chat & Admin `/admin`. |
| **Backend (`be/`)** | Go 1.27 · Encore.go · `pgx/v5` · `regexp2` · SSE · VietQR QuickLink · SePay Webhook | REST & SSE API, tính toán tiền tệ/trả góp số nguyên VND, auto-migrate `EnsureSchema`, quản lý đơn hàng, biên lai & phiếu hỗ trợ. |
| **AI — Điều phối & LLM** | `CloudWeGo Eino` (`github.com/cloudwego/eino`) + OpenAI-compatible HTTP client (GLM-5.3-Flash / Gemini 2.5 Flash) | Điều phối vòng lặp Agent–Tool–Guardrail, lưu trạng thái phiên PostgreSQL, tự chuyển dự phòng khi lỗi/timeout. |
| **AI — Tìm kiếm & RAG** | Self-hosted `intfloat/multilingual-e5-small` (384 chiều, `embedder/`) + Lightweight GraphRAG trên PostgreSQL (`pgvector` + `kb_edges`) | Tạo vector 384 chiều không phụ thuộc API ngoài (dùng tiền tố `query:` / `passage:`); kết hợp hybrid search và mở rộng quan hệ 1-hop. |
| **AI — Kiểm duyệt & Trace** | 5 Guardrails thuần Go (`be/internal/guardrails/`) + Trace JSONB & X-Ray (`/admin`) + Langfuse Cloud | Chặn bịa số tiền/SKU/trạng thái đơn/SĐT và chống phát lại bill cũ; theo dõi độ trễ/trace LLM. |
| **Hạ tầng & Deploy** | Docker Compose (`db`, `embedder`, `be`) · Vercel (FE) · AWS EC2 + Caddy HTTPS + PostgreSQL/pgvector | Môi trường dev đồng nhất (`db:5433`, `embedder:8001`, `encore run :4000`); deploy online ổn định tới hết `11/12/2026`. |

---

## 6. Cấu trúc Monorepo

```text
momo-ai-sales-agent/
├─ README.md                      # Hướng dẫn cài đặt, chạy nhanh & khai báo công nghệ/nguồn gốc
├─ CONTRIBUTING.md                # Quy trình Git Flow, Conventional Commits & tạo PR
├─ docker-compose.yml             # Chạy db (pgvector), embedder (384d), be (Encore prod profile)
├─ .env.example                   # Mẫu biến môi trường gốc (copy thành .env)
├─ .github/
│  ├─ CODEOWNERS                  # @duy23520375 review mặc định mọi PR
│  ├─ pull_request_template.md    # Mẫu PR chuẩn kèm checklist CI & test
│  ├─ ISSUE_TEMPLATE/feature.yml  # Mẫu tạo issue tính năng
│  └─ workflows/ci.yml            # CI: gitleaks + go vet/test/encore test (BE) + lint/tsc/build (FE)
├─ embedder/                      # Dịch vụ Python độc lập host model embedding 384 chiều
├─ be/                            # Encore.go + CloudWeGo Eino + GraphRAG + Guardrails + Seed + Tests
│  ├─ api/                        # HTTP helpers & validation (`ctx`, SSE, JSON)
│  ├─ techdesk/                   # Service Encore, HTTP endpoints & auto-migrate
│  ├─ internal/                   # agent, guardrails, business, catalog, orders, payments, retrieval, auth, migrate, seed, store...
│  ├─ cmd/seed/                   # Lệnh CLI nạp dữ liệu tổng hợp & embedding 384d
│  ├─ data/                       # Bộ dữ liệu giả lập (50 SKU, 20 FAQ, 124 edges, ảnh mẫu)
│  └─ testdata/                   # Benchmark & kiểm tra tương thích FE↔BE (`fe_client_parity.mjs`)
└─ fe/                            # Next.js 16 App Router (TypeScript)
```

---

## 7. Thiết kế Database (PostgreSQL + `pgvector`)

| Bảng | Các cột chính | Mục đích |
| :--- | :--- | :--- |
| `products` | `sku` (PK), `name`, `category`, `brand`, `price` (VND `BigInteger`), `stock`, `warranty_months`, `description`, `specs` (JSONB), `wholesale_min_qty`, `wholesale_discount_pct`, `image_url`, `embedding` (`vector(384)`), `created_at` | Danh mục SKU thật, thông số tương thích & tồn kho |
| `faqs` | `id` (PK), `topic`, `question`, `answer`, `embedding` (`vector(384)`) | Chính sách bảo hành, trả góp, ship, xử lý lỗi |
| `kb_edges` | `id` (PK), `src_type`, `src_id`, `rel` (`ACCESSORY_OF \| COMPATIBLE_WITH \| TROUBLESHOOTS \| RELATED`), `dst_type`, `dst_id` | Đồ thị liên kết sản phẩm – phụ kiện – FAQ sửa lỗi (1-hop) |
| `customers` | `id` (PK), `name`, `phone` (UNIQUE), `email`, `customer_type` (`retail \| b2b`), `profile` (JSONB), `created_at` | Hồ sơ khách hàng & nhận diện khách quen |
| `chat_sessions` | `id` (PK), `customer_id` (FK nullable), `stage`, `cart` (JSONB), `slots` (JSONB), `created_at`, `updated_at` | Trạng thái phiên chat & giỏ hàng tạm |
| `chat_messages` | `id` (PK), `session_id` (FK), `role`, `content`, `trace` (JSONB), `created_at` | Lịch sử hội thoại & trace kiểm chứng |
| `orders` | `id` (PK), `order_code` (UNIQUE), `customer_id` (FK nullable), `items` (JSONB), `subtotal`, `discount`, `total`, `payment_method`, `installment_months`, `payment_status`, `order_status`, `shipping_address`, `created_at` | Đơn hàng thật đã chốt |
| `payment_receipts` | `id` (PK), `order_code`, `tx_ref` (**UNIQUE**), `amount`, `content`, `risk_status`, `risk_reason`, `created_at` | Đối soát bill & chặn trùng mã giao dịch |
| `tickets` | `id` (PK), `code` (UNIQUE: `BH-...` / `AP-...`), `kind` (`warranty \| approval`), `order_code`, `status`, `priority`, `summary`, `payload` (JSONB), `comments` (JSONB), `created_at` | Phiếu bảo hành & hàng đợi ca chờ chủ shop duyệt |

---

## 8. Thiết kế Agent (`CloudWeGo Eino`) & Bộ 9 Tools

### State của Agent (`be/internal/agent/state.go`)
- `Messages`: Lịch sử tin nhắn hội thoại (`[]*schema.Message`).
- `TurnID`: Mã duy nhất của lượt hiện tại để lọc chính xác tool calls & artifacts trong lượt.
- `Records`: Danh sách kết quả gọi tool `(TurnID, ToolCallID, Name, OK, Output)`.
- `guardRetries`: Số lần tự sửa sau khi Guardrail chặn (tối đa `1` lần).

### Vòng lặp Agent (`be/internal/agent/orchestrator.go`)
`UserMessage → agentStep (LLM + Context) → (nếu có tool_calls → 9 Tools → agentStep) → Guardrails → (nếu vi phạm & guardRetries < 1 → agentStep | ngược lại → Final SSE)`

### Chế độ `MockLLM` (`be/internal/agent/llm.go`)
Khi chưa cấu hình API key (`LLM_MODE=auto` hoặc `LLM_MODE=mock`), `MockLLM` tự động gọi `search_products` / tool nghiệp vụ tương ứng lấy dữ liệu thật từ Postgres, giúp chạy thử E2E deterministic không phụ thuộc bên thứ ba.

### Danh sách 9 Tools nghiệp vụ (`be/internal/agent/tools.go`)

| # | Tool | Mô tả ngắn | Trạng thái |
| :-: | :--- | :--- | :---: |
| 1 | `search_products` | Tìm kiếm hybrid (vector 384d + ILIKE) + mở rộng 1-hop phụ kiện từ `kb_edges` | ✅ Hoàn tất |
| 2 | `search_faq` | Tìm kiếm chính sách bán hàng, bảo hành, trả góp & hướng dẫn sửa lỗi | ✅ Hoàn tất |
| 3 | `calculate_quote` | Tính tổng tiền, giảm giá sỉ (5%/10%), kiểm kho & lịch trả góp 0% bằng số nguyên VND ở server | ✅ Hoàn tất |
| 4 | `save_customer_profile` | Lưu thông tin khách hàng & nhận diện khách quen qua SĐT | ✅ Hoàn tất |
| 5 | `create_order_with_qr` | Tạo đơn hàng `DH-xxxx` trong transaction trừ kho (`FOR UPDATE`) & sinh link VietQR động | ✅ Hoàn tất |
| 6 | `verify_payment_receipt` | Dùng Vision đọc bill chuyển khoản, đối chiếu số tiền/nội dung & chặn trùng `tx_ref` | ✅ Hoàn tất |
| 7 | `verify_and_lookup_order` | Xác thực khớp `Mã đơn + SĐT` trước khi trả thông tin đơn & bảo hành | ✅ Hoàn tất |
| 8 | `upsert_support_ticket` | Tạo phiếu bảo hành `BH-xxxx` hoặc nối comment vào phiếu cùng sự cố | ✅ Hoàn tất |
| 9 | `request_owner_approval` | Tạo yêu cầu chờ chủ shop duyệt (`AP-xxxx`: giảm sỉ >10%, bill nghi giả, đổi trả) | ✅ Hoàn tất |

---

## 9. 5 Chốt Chặn Guardrails (`be/internal/guardrails/checks.go`)

Mọi câu trả lời cuối cùng của Agent đều đi qua kiểm tra thuần Go (`Guardrails` + `regexp2`, không I/O, có test đơn vị):

1. **Tính tiền & Số tiền có căn cứ (`ungrounded_amount`):** Mọi số tiền kèm đơn vị tiền tệ (`đ`, `₫`, `VNĐ`, `VND`) xuất hiện trong câu trả lời phải khớp giá trị số nguyên xuất hiện trong kết quả tool thành công của phiên (cho phép nhắc lại mốc ngân sách do chính khách nêu ở ngữ cảnh ngân sách, vẫn chặn bịa giá/tổng đơn/kỳ góp).
2. **Ràng buộc SKU thật (`unknown_sku`):** Mọi mã SKU dạng `[A-Z]{2,4}-\d{3}` được nhắc tới phải tồn tại trong kết quả tool của phiên.
3. **Chống bịa hành động (`fabricated_action`):**
   - Nói *"đã tạo/lên/chốt đơn"* chỉ hợp lệ khi có `create_order_with_qr` thành công.
   - Nói *"đã tạo/mở/ghi nhận phiếu"* chỉ hợp lệ khi có `upsert_support_ticket` thành công.
   - Nói *"đã nhận/xác nhận thanh toán thành công"* chỉ hợp lệ khi `verify_payment_receipt` thành công với `risk_status == "valid"` hoặc đơn được xác nhận `paid` từ DB thời gian thực.
   - Mọi mã `DH-xxxx`, `BH-xxxx`, `AP-xxxx` được nhắc phải có trong output tool hoặc do khách nhắc tới.
4. **Chống gian lận Bill chuyển khoản (`replay_receipt` / `tx_ref UNIQUE`):** Cưỡng chế ở tầng DB (`UNIQUE` trên `payment_receipts.tx_ref`), kiểm tra trùng/lệch số tiền/tài khoản trong `verify_payment_receipt` và chặn LLM khẳng định biên lai hợp lệ khi `risk_status != "valid"`.
5. **Chống bịa số điện thoại (`ungrounded_phone`):** Mọi SĐT di động Việt Nam xuất hiện trong câu trả lời phải khớp với SĐT khách đã nhắn hoặc dữ liệu trả về từ tool thành công.

---

## 10. API Contract

Xem chi tiết tại [docs/API_CONTRACT.md](./API_CONTRACT.md).

---

## 11. Dữ liệu giả lập (`be/data/`)

- **Baseline v0.1 (đã có sẵn):** `12` SKU đồ công nghệ (`KB-001..003`, `MS-001..002`, `HUB-001`, `CHG-001..002` trong đó `CHG-002` có `stock = 0`, `HP-001`, `LMP-001`, `WR-001`, `ST-001`), `6` mục FAQ, ~`10` cạnh đồ thị `kb_edges`, `2` khách hàng mẫu, `1` đơn hàng cũ `DH-0001`.
- **Mục tiêu hoàn thiện M1:** Mở rộng lên `25–30` SKU, ~`15` mục FAQ, đầy đủ cạnh GraphRAG, `5` đơn hàng cũ, `2` mã giao dịch `tx_ref` đã sử dụng để test chống bill trùng và bộ ảnh test nhanh.

---

## 12. Lộ trình & Danh sách Đầu việc (Milestones & Issues)

> Các Issue trên GitHub đóng vai trò danh sách việc chính thức của toàn đội. Mọi thành viên tự chọn issue phù hợp, tạo nhánh làm việc và mở Pull Request để review.

### Milestone 1 — `M1 Core MVP` (24/11 → 29/11/2026)
- #1 [AI][P0] Hoàn thiện prompt & luồng Lead→Sale→Care (stage/slots, đáp trước hỏi sau, khách Hot B2B)
- #2 [BE][P0] Tool `save_customer_profile` + nhận diện khách quen theo SĐT
- #3 [BE][P0] Tool `create_order_with_qr` (xác nhận lượt riêng, transaction trừ kho, sinh `DH-xxxx`, VietQR artifact)
- #4 [AI][P0] Tool `verify_payment_receipt` – Vision đọc bill, đối chiếu số tiền/nội dung, chặn trùng `tx_ref` (Guardrail #4)
- #5 [BE][P0] Tools `verify_and_lookup_order` + `upsert_support_ticket` (gộp follow-up cùng sự cố)
- #6 [BE][P1] Tool `request_owner_approval` + API list/approve/reject
- #7 [AI][P0] Ảnh đầu vào (ảnh góc bàn / danh sách mua) → route Gemini Vision + FE upload
- #8 [DATA][P0] Mở rộng dữ liệu giả lập: 25–30 SKU, ~15 FAQ, edges GraphRAG, 5 đơn cũ, 2 tx_ref đã dùng, bộ ảnh test
- #9 [AI][P1] Checkpointer Postgres + lưu `chat_messages`/trace
- #10 [FE][P0] Hoàn thiện UI chat (artifact đẹp, trạng thái đang xử lý, responsive, lỗi mạng)
- #11 [FE][P1] 5 nút "Thử nhanh kịch bản" cho BGK

### Milestone 2 — `M2 Hoàn thiện & Deploy` (30/11 → 01/12/2026)
- #12 [DEVOPS][P0] Deploy: FE Vercel, BE+embedder (HF Spaces Docker hoặc VPS) + Neon Postgres + keep-alive cron + CORS prod
- #13 [AI][P1] Langfuse Cloud callback + bộ 20 câu eval hồi quy (`be/scripts/eval.py`)
- #14 [FE][P2] Live Inspector panel (đơn/tồn kho, hàng đợi duyệt, AI trace) – Phase 2
- #15 [BE][P1] Rate-limit + tài khoản demo BGK

### Milestone 3 — `M3 Nộp bài` (02/12 → 03/12/2026)
- #16 [DOCS][P0] Hướng dẫn sử dụng 1 trang A4 + README nộp bài (công nghệ, thư viện, model, dữ liệu, tài sản có sẵn)
- #17 [DOCS][P0] Slide ≤10 trang + video demo ≤3 phút (Google Drive, "Bất kỳ ai có link – Người xem")

---

## 13. Quy trình làm việc & Definition of Done

- **Nhánh làm việc:** `feat/<số-issue>-<mô-tả-ngắn>` hoặc `fix/<số-issue>-<mô-tả-ngắn>`.
- **Commit:** Theo chuẩn Conventional Commits (`feat(...)`, `fix(...)`, `docs(...)`, `test(...)`, `chore(...)`).
- **Pull Request & Review:**
  - Dùng template PR mặc định (`.github/pull_request_template.md`), điền `Closes #<id>`.
  - Cần tối thiểu **1 approval** từ `@duy23520375` và **CI xanh** (`gitleaks`, `be`, `fe`).
  - Merge bằng **Squash and merge** để giữ `main` luôn sạch và có thể demo mọi thời điểm.
- **Definition of Done (DoD):**
  - Code chạy đúng yêu cầu acceptance criteria của issue.
  - Có unit/integration test cho mọi logic nghiệp vụ mới.
  - Cập nhật `docs/API_CONTRACT.md` / `docs/PLAN.md` nếu đổi API hoặc schema.
  - Có migration Alembic nếu đổi cấu trúc DB.
  - Đính kèm ảnh/GIF minh họa trong PR nếu thay đổi UI hoặc luồng hội thoại.

---

## 14. Tuân thủ thể lệ cuộc thi

- Giữ GitHub repository ở chế độ **Private** xuyên suốt đến hết ngày **`11/12/2026`**.
- Toàn bộ mã nguồn, prompt, dữ liệu mẫu do đội **tự xây mới 100%** dưới dạng dữ liệu giả lập (synthetic), không sử dụng mã nguồn hay dữ liệu nội bộ bên ngoài.
- File `README.md` khai báo trung thực toàn bộ công nghệ, thư viện mã nguồn mở, model AI và dữ liệu đã dùng.
- Trước khi nén `.zip` nộp bài, kiểm tra xóa sạch toàn bộ file `.env` / `.env.local` chứa key thật (chỉ giữ `.env.example`).

---

## 15. Rủi ro & Phương án dự phòng

| Rủi ro | Phương án xử lý |
| :--- | :--- |
| Cold-start / rate-limit API GLM miễn phí | Tự động fallback sang `Gemini 2.5 Flash` trong `be/internal/agent/llm.go`. |
| Cold-start / gián đoạn dịch vụ trên cloud | Tách FE lên Vercel (CDN không ngủ đông); BE/DB/Embedder chạy container Docker trên AWS EC2 với Caddy HTTPS & health check `/health`. |
| Vision đọc nhầm số tiền hoặc mã giao dịch trên ảnh bill | Bắt buộc kiểm tra đối chiếu + trùng `tx_ref`; mọi ca nghi ngờ đẩy về hàng đợi *Chờ chủ shop duyệt* (`AP-...`). |
