# API Contract — TechDesk AI Sales Agent

Tài liệu đặc tả giao tiếp giữa Frontend (`fe/`) và Backend (`be/`). Mọi PR thay đổi endpoint, payload hoặc SSE event bắt buộc cập nhật file này trong cùng PR.

> **Nguyên tắc Streaming & Guardrail:** Backend **không stream token thô trực tiếp từ LLM** ra client. Toàn bộ câu trả lời phải đi qua node kiểm duyệt (`Guardrails`) xong xuôi mới phát event `message` (sau đó Frontend có thể chạy hiệu ứng typewriter).

---

## 1. `GET /health`

Kiểm tra trạng thái kết nối Database, Embedder 384d và chế độ LLM đang chạy.

**Response `200 OK`:**
```json
{
  "status": "ok",
  "db": "ok",
  "embedder": "ok",
  "llm_mode": "mock"
}
```
- `status`: `"ok"` khi cả `db` và `embedder` đều `"ok"`, ngược lại `"degraded"`.
- `db`: `"ok"` | `"error"`
- `embedder`: `"ok"` | `"error"`
- `llm_mode`: `"mock"` | `"live"`

---

## 2. `GET /api/products`

Lấy danh sách sản phẩm trong DB (phục vụ kiểm tra dữ liệu và debug nhanh trên Frontend).

**Query params:**
- `q` *(string, optional)*: Từ khóa tìm theo tên, SKU, thương hiệu hoặc mô tả (`ILIKE`).
  Nếu `q` chỉ là mã sản phẩm, các dạng `MS-001`, `ms-001` và `ms001` đều tra đúng SKU
  và trả tối đa một sản phẩm. Mã không tồn tại trả danh sách rỗng.
- `limit` *(int, optional, default `10`, min `1`, max `50`)*

**Response `200 OK`:**
```json
{
  "items": [
    {
      "sku": "KB-001",
      "name": "Bàn phím cơ không dây KeyFlow K2 Pro (Mac/Win)",
      "category": "Bàn phím cơ",
      "brand": "KeyFlow",
      "price": 1890000,
      "stock": 18,
      "warranty_months": 12,
      "description": "Bàn phím cơ 75% hỗ trợ Mac/Windows...",
      "specs": {
        "os_compat": ["macOS", "Windows"],
        "connection": ["Bluetooth 5.1", "USB-C"]
      },
      "image_url": null,
      "wholesale_min_qty": 10,
      "wholesale_discount_pct": 5
    }
  ],
  "total": 1
}
```
*(`wholesale_min_qty` / `wholesale_discount_pct`: ngưỡng tổng số món và % chiết khấu sỉ mà `calculate_quote` áp dụng. Frontend chỉ dùng để hiển thị tiến độ "mở khóa giá sỉ" trong ngăn kéo báo giá, không tự tính tiền.)*

### `GET /api/products/compatibility`

Ống kính tương thích: nhãn cho từng SKU với loại máy khách đang dùng, suy ra từ `specs` (`os_compat`, `connection`, `host_port`, `connector`, `power_w`, `ports`, `max_laptop_inch`) trong `app/services/compat_core.py`.

**Query params** (cần một trong hai):
- `device` *(string)*: `macbook` | `windows-usbc` | `windows-usba` | `ipad`
- `device_text` *(string, ≤255)*: tên máy tự do trong hồ sơ khách (vd `MacBook Air M2`), Backend tự đoán `device`.

**Response `200 OK`:**
```json
{
  "device": {"key": "macbook", "label": "MacBook (USB-C / Thunderbolt)"},
  "devices": [{"key": "macbook", "label": "MacBook (USB-C / Thunderbolt)"}],
  "items": [
    {"sku": "CAM-002", "status": "warn", "reason": "Cần thêm hub USB-C ra USB-A", "suggest_sku": "HUB-003"},
    {"sku": "KB-001", "status": "ok", "reason": "Kết nối Bluetooth, không cần cổng", "suggest_sku": null}
  ]
}
```
`status`: `ok` (cắm thẳng) · `warn` (cần thêm phụ kiện, có thể kèm `suggest_sku`) · `no` (không hỗ trợ) · `neutral` (không phụ thuộc máy). `422` khi không nhận ra loại máy.

---

## 3. Tải ảnh đầu vào (`POST /api/uploads` & `GET /api/uploads/{image_ref}`)

### `GET /api/products/compatibility/{sku}`

Dùng cho trang chi tiết `/san-pham/{sku}` (đặt sau `/compatibility` vì Encore không cho tham số trùng vị trí với route tĩnh ở trên): nhãn tương thích của **một** SKU với từng loại máy hỗ trợ (cùng logic `compat_core` của endpoint trên) và tối đa 6 sản phẩm đi kèm lấy từ `kb_edges` (`ACCESSORY_OF`, `COMPATIBLE_WITH`, `RELATED`). SKU không tồn tại trả `404`.

```json
{
  "sku": "HUB-004",
  "devices": [
    {"key": "macbook", "label": "MacBook (USB-C/Thunderbolt)", "status": "ok", "reason": "Cắm thẳng cổng USB-C của máy", "suggest_sku": null}
  ],
  "related": [
    {"sku": "CBL-002", "name": "Cáp Thunderbolt 4", "price": 590000, "stock": 20, "rel": "COMPATIBLE_WITH"}
  ]
}
```

### `POST /api/uploads`

Nhận `multipart/form-data` với trường `file`. File tối đa **5 MiB**, toàn bộ body multipart tối đa **5 MiB + 64 KiB**. Backend kiểm tra magic bytes, MIME và khả năng giải mã ảnh (`image/png`, `image/jpeg`, `image/webp`). Tổng số pixel của tất cả khung hình tối đa **25 triệu**. Ảnh hợp lệ được lưu bằng tên ngẫu nhiên `img_<24hex>`.

Nếu PNG chỉ thiếu 1–4 byte CRC ở cuối khối `IEND`, backend bổ sung các byte đó rồi kiểm tra lại giới hạn dung lượng, cấu trúc và khả năng giải mã trước khi lưu. `size_bytes` là dung lượng của file đã lưu.

Backend luôn áp giới hạn theo IP. Client có thể gửi `X-Chat-Session-Id` tối đa 128 ký tự để áp thêm giới hạn theo phiên.

**Response `200 OK`:**
```json
{
  "ok": true,
  "image_ref": "img_4e9a1c8b7f024d6a9c3e12ab",
  "mime_type": "image/png",
  "size_bytes": 184320,
  "url": "/api/uploads/img_4e9a1c8b7f024d6a9c3e12ab"
}
```
- **Mã lỗi kiểm duyệt:** `400` (file rỗng), `413` (file, body hoặc tổng số pixel vượt giới hạn), `415` (sai định dạng, MIME khai báo không khớp hoặc ảnh hỏng không thể phục hồi), `422` (mã phiên không hợp lệ). Áp dụng cùng quy tắc truy cập demo và `429` như chat bên dưới.
- **`503`:** máy chủ không ghi được file vào `UPLOAD_DIR` (thiếu quyền ghi khi container chạy user không phải root, đĩa đầy...). Trả JSON `{"detail": "..."}` tiếng Việt kèm header CORS để Frontend hiển thị đúng lý do; nguyên nhân chi tiết ghi ở log backend.

### `GET /api/uploads/{image_ref}`

Trả ảnh đã upload (`img_<24hex>`) hoặc ảnh mẫu kiểm thử trong kho dữ liệu synthetic (`sample:<tên_file>`, ví dụ `sample:b2b_shopping_list.png`, `sample:bill_valid_DH0005.png`, `sample:desk_setup_sample.png`) kèm header `X-Content-Type-Options: nosniff`. Trả `404` nếu `image_ref` không tồn tại hoặc không hợp lệ.

---

## 4. `POST /api/chat/stream`

Gửi một lượt hội thoại (văn bản và/hoặc `image_ref`) và nhận luồng **Server-Sent Events (SSE)** (`Content-Type: text/event-stream`). Khi lượt mang theo `image_ref`, Backend nạp dữ liệu ảnh thành message đa phương thức và định tuyến riêng sang Vision model (ưu tiên `glm-5.3-flash` đa phương thức khi có `GLM_API_KEY`, dự phòng Gemini Vision rồi `GLM_VISION_BACKUP_MODEL`, mặc định `glm-4.6v`). Khi lượt kết thúc, Backend (Encore.go + CloudWeGo Eino) tự động upsert `chat_sessions` (`thread_id = session_id` trên PostgreSQL) và lưu cặp tin nhắn `user` / `assistant` vào `chat_messages` kèm `trace` (`turn_id`, `image_ref`, `latency_ms`, `tool_calls`, `tools`, `guardrail`, `artifacts`).

**Request body:**
```json
{
  "session_id": "550e8400-e29b-41d4-a716-446655440000",
  "message": "tư vấn bàn phím cơ cho macbook",
  "image_ref": "img_4e9a1c8b7f024d6a9c3e12ab"
}
```
*(Trường `image_ref` tùy chọn; `message` có thể để trống khi đã đính kèm `image_ref`, khi đó Backend dùng lời nhắc mặc định tiếng Việt.)*

Giới hạn `message` là **4.000 ký tự**, `session_id` và `image_ref` tối đa **128 ký tự**, toàn bộ JSON tối đa **64 KiB**. Gửi mã demo qua header `X-Demo-Access-Code` khi Backend đã bật `DEMO_ACCESS_CODE`. Mã chỉ dùng cho POST chat và upload. Các lỗi bảo vệ được trả bằng HTTP với JSON `{"detail": "..."}` trước khi mở SSE.

| HTTP | Khi nào |
| ---: | --- |
| `401` | Thiếu hoặc sai mã truy cập demo khi đã cấu hình và còn lượt nhập mã |
| `403` | Gửi ảnh biên lai mẫu hợp lệ `sample:bill_valid_*` khi `LLM_MODE=live` và chưa bật `ALLOW_PAYMENT_SIMULATION` *(hai ảnh mẫu chống gian lận `sample:bill_duplicate_txref.png` và `sample:bill_wrong_amount_DH0005.png` luôn được phép thử vì bị từ chối đối soát)* |
| `413` | Tổng body vượt giới hạn, kể cả upload gửi theo từng chunk |
| `422` | Input không thỏa schema, ví dụ tin nhắn quá dài |
| `429` | Hết lượt chat/tải ảnh theo IP hoặc phiên, hoặc hết lượt nhập mã sai theo IP. `Retry-After` cho biết số giây nên chờ. |

**Khách đã đăng nhập (tùy chọn):** gửi thêm header `Authorization: Bearer <token>` (token từ §7). Backend đưa hồ sơ khách (họ tên, SĐT, email, địa chỉ mặc định, loại khách, công ty/MST, thiết bị, 3 đơn gần nhất) vào ngữ cảnh Agent qua `configurable.customer_id` và `configurable.password_tag` (đóng gói dạng JSON một dòng đã khử ký tự điều khiển): trợ lý chào bằng tên và không hỏi lại thông tin đã có, nhưng **vẫn phải ghi đủ họ tên, SĐT, địa chỉ trong bản tóm tắt đơn và chờ khách xác nhận** trước khi gọi `create_order_with_qr`. Phiên chat được gắn vào tài khoản (`chat_sessions.customer_id`); nếu `session_id` đã gắn với một tài khoản có mật khẩu thì tài khoản khác hoặc phiên chưa xác thực không được dùng lại cùng `session_id` đó (`403`). Token sai/hết hạn trên phiên mới không làm lỗi request — lượt chat chạy như khách vãng lai.

Chat dùng `session_id` để áp giới hạn theo phiên. Upload dùng `X-Chat-Session-Id` nếu có. Cả hai có bộ đếm riêng theo IP và phiên. Khi bật mã demo, yêu cầu thiếu hoặc sai mã chỉ tính vào giới hạn 10 lượt/phút theo IP, dùng chung giữa chat và tải ảnh. Yêu cầu có mã đúng vẫn được xét theo quota chat/tải ảnh dù đã hết lượt nhập mã sai. CORS preflight và các lượt `GET` ngoài hai route POST không tiêu tốn token.

### Thứ tự các SSE Events

Mỗi event theo chuẩn `event: <tên_event>\ndata: <json_utf8>\n\n`.

| Thứ tự | Event | Payload (`data`) | Ý nghĩa |
| :---: | :--- | :--- | :--- |
| 1 | `session` | `{"session_id": "...", "turn_id": "..."}` | Định danh phiên và mã lượt (`turn_id`) |
| 2 | `tool_start` | `{"name": "search_products", "args": {...}}` | Phát ngay khi Agent chuẩn bị gọi tool *(có thể lặp 0..N lần)* |
| 3 | `tool_end` | `{"name": "search_products", "ok": true, "summary": "Tìm thấy 3 sản phẩm"}` | Kết quả tóm tắt sau khi tool chạy xong |
| 4 | `guardrail` | `{"passed": true, "violations": [], "retried": false}` | Kết quả 5 chốt chặn kiểm duyệt (`ungrounded_amount`, `unknown_sku`, `fabricated_action`, `replay_receipt`, `ungrounded_phone`) |
| 5 | `message` | `{"text": "...", "artifacts": [...]}` | Câu trả lời cuối cùng đã qua Guardrail kèm thẻ UI (`artifacts`) |
| * | `error` | `{"message": "..."}` | Chỉ phát nếu phát sinh lỗi hệ thống trong lượt |
| 6 | `done` | `{}` | Kết thúc luồng SSE |

### Định dạng `artifacts` trong event `message`

Khi khách tra thông tin của đúng một mã sản phẩm, artifact `products` có tối đa một
sản phẩm. Các gợi ý liên quan, nếu có, nằm trong `related` của sản phẩm đó.

1. **`products`** — Thẻ sản phẩm gợi ý:
```json
{
  "type": "products",
  "items": [
    {
      "sku": "KB-001",
      "name": "Bàn phím cơ không dây KeyFlow K2 Pro (Mac/Win)",
      "price": 1890000,
      "stock": 18,
      "image_url": null,
      "related": [
        {"sku": "WR-001", "name": "Kê tay gỗ óc chó công thái học 75%", "rel": "ACCESSORY_OF"}
      ]
    }
  ]
}
```

2. **`quote`** — Bảng báo giá & lịch trả góp 0% (tính 100% ở Backend bằng `Decimal`):
```json
{
  "type": "quote",
  "lines": [
    {
      "sku": "HUB-001",
      "name": "Hub USB-C 7-in-1 Pro",
      "qty": 2,
      "unit_price": 890000,
      "line_total": 1780000
    }
  ],
  "subtotal": 1780000,
  "discount": 0,
  "total": 1780000,
  "installment": {
    "months": 6,
    "monthly": 296667,
    "final_monthly": 296665
  },
  "warnings": []
}
```
*(Nếu không chọn trả góp hoặc không đủ điều kiện `>= 1.500.000₫` / kỳ hạn khác `3|6`, `installment` trả `null` và kèm mã cảnh báo trong `warnings`.)*

`monthly` áp dụng cho các kỳ đầu. `final_monthly` là số tiền kỳ cuối đã điều chỉnh làm tròn để tổng các kỳ khớp `total`. Báo giá lưu từ trước có thể thiếu `final_monthly`.

3. **`qr`** — Mã VietQR thanh toán động (`amount` luôn khớp `Order.total` để đối chiếu biên lai):
```json
{
  "type": "qr",
  "order_code": "DH-0002",
  "amount": 1780000,
  "url": ""
}
```
Khi chưa cấu hình tài khoản nhận tiền, `url` là chuỗi rỗng, các trường `bank_id`, `account_no`, `account_name` và `add_info` vắng mặt. Đơn vẫn ở trạng thái chờ thanh toán. FE hiển thị trạng thái chờ thông tin thay cho ảnh và thao tác chuyển khoản. Khi có tài khoản, `url` chứa ảnh VietQR kèm các trường chuyển khoản.

Nếu bật `ALLOW_DEMO_VIETQR=true` trên local, tài khoản mẫu trong `.env` có thể tạo VietQR kiểm thử. Artifact mang `is_demo: true`. Cờ này mặc định tắt và độc lập với `ALLOW_PAYMENT_SIMULATION`.

*(Nếu `create_order_with_qr` thất bại, tool trả `ok: false` với các mã lỗi `CONFIRMATION_REQUIRED`, `MISSING_CUSTOMER_INFO`, `INVALID_PHONE`, `INVALID_PAYMENT_METHOD`, `INVALID_ITEMS`, `UNKNOWN_SKU`, `OUT_OF_STOCK`, `INSUFFICIENT_STOCK`, `INSTALLMENT_NOT_ELIGIBLE`, `ORDER_CREATION_FAILED`; các ca hết/thiếu hàng kèm danh sách `related` sản phẩm thay thế còn kho.)*

4. **`order`** — Thẻ trạng thái đơn hàng `DH-xxxx` (phát khi tạo đơn `create_order_with_qr` — với đơn VietQR/trả góp sẽ phát kèm cả `order` và `qr` — hoặc khi tra cứu xác thực đơn `verify_and_lookup_order` kèm bảo hành từng SKU):
```json
{
  "type": "order",
  "order_code": "DH-0001",
  "order_status": "delivered",
  "payment_status": "paid",
  "payment_method": "vietqr",
  "installment_months": null,
  "subtotal": 1890000,
  "discount": 0,
  "total": 1890000,
  "created_at": "2026-11-01T03:00:00+00:00",
  "items_warranty": [
    {
      "sku": "KB-001",
      "name": "Bàn phím cơ không dây KeyFlow K2 Pro (Mac/Win)",
      "qty": 1,
      "warranty_months": 12,
      "in_warranty": true,
      "warranty_remaining_days": 340,
      "exchange_1to1_eligible": false
    }
  ]
}
```

5. **`ticket`** — Thẻ phiếu bảo hành / hỗ trợ `BH-xxxx` (phát khi `upsert_support_ticket` tạo mới hoặc gộp bình luận):
```json
{
  "type": "ticket",
  "action": "created",
  "code": "BH-0001",
  "order_code": "DH-0001",
  "status": "open",
  "priority": "normal",
  "summary": "Bàn phím KB-001 bị chập chờn Bluetooth sau khi đã reset theo FAQ",
  "comment_count": 1,
  "latest_comment": null
}
```

6. **`approval`** — Thẻ yêu cầu trình chủ shop duyệt `AP-xxxx` (phát khi `request_owner_approval` tạo/cập nhật yêu cầu vượt thẩm quyền; không phát lịch sử `comments` nội bộ ra SSE):
```json
{
  "type": "approval",
  "action": "created",
  "code": "AP-0001",
  "approval_kind": "b2b_discount",
  "order_code": null,
  "status": "pending",
  "priority": "normal",
  "summary": "Công ty ABC mua 15 bàn phím KB-001 xin giảm 15%",
  "requested_discount_pct": 15
}
```

### `GET /api/chat/sessions/{session_id}`

Tải lại lịch sử hội thoại, tool trace, trạng thái Guardrail và `artifacts` theo `session_id` để Frontend khôi phục nguyên vẹn đoạn chat khi tải lại trang (F5). Nếu phiên đã gắn với tài khoản có mật khẩu, bắt buộc gửi kèm `Authorization: Bearer <token>` của đúng chủ tài khoản đó (sai/thiếu trả `403`).

**Response `200 OK` (khi phiên chưa có tin nhắn nào):**
```json
{
  "session_id": "550e8400-e29b-41d4-a716-446655440000",
  "exists": false,
  "stage": "consult",
  "slots": {},
  "messages": []
}
```

**Response `200 OK` (khi phiên đã lưu lịch sử):** `slots` gộp các thông tin khách **tự cung cấp** trong phiên qua `save_customer_profile` (`name`, `phone`, `email`, `customer_type`, `device`, `budget`, `company`, `tax_id`, `address`, `notes`), kể cả khi khách chưa cho SĐT (tên công ty/MST được ghi nhận vào phiên và tự gộp vào hồ sơ khi khách cung cấp SĐT). `slots` không bao giờ chứa dữ liệu cũ đọc từ hồ sơ khách.
```json
{
  "session_id": "550e8400-e29b-41d4-a716-446655440000",
  "exists": true,
  "stage": "consult",
  "slots": {"name": "Tuấn", "phone": "0988777666", "device": "MacBook Air M3", "budget": 3000000},
  "messages": [
    {
      "id": "msg-1",
      "role": "user",
      "text": "tư vấn bàn phím cơ cho macbook",
      "image_ref": null,
      "image_url": null,
      "tools": [],
      "guardrail": null,
      "artifacts": [],
      "latency_ms": null,
      "created_at": "2026-11-25T03:00:00+00:00"
    },
    {
      "id": "msg-2",
      "role": "assistant",
      "text": "Dạ bên em gợi ý mẫu KeyFlow K2 Pro (KB-001) hỗ trợ macOS ạ.",
      "tools": [
        {"name": "search_products", "status": "done", "summary": "Tìm thấy 3 kết quả"}
      ],
      "guardrail": {"passed": true, "violations": [], "retried": false},
      "artifacts": [
        {"type": "products", "items": []}
      ],
      "latency_ms": 420,
      "created_at": "2026-11-25T03:00:01+00:00"
    }
  ]
}
```

---

## 5. Quản trị Hàng đợi Chủ shop duyệt (HITL — `AP-xxxx`)

Toàn bộ nhóm `/api/approvals` yêu cầu `Authorization: Bearer <owner_token>` theo mục 8. Thiếu token hoặc token không hợp lệ trả `401`, token khách hàng trả `403`.

### `GET /api/approvals`

Lấy danh sách yêu cầu chờ/đã duyệt (`kind="approval"` trong bảng `tickets`), sắp xếp mới nhất trước. Trường `total` trả về **tổng số bản ghi khớp bộ lọc trước khi cắt `limit`**.

**Query params:**
- `status` *(string, optional)*: `pending` | `open` | `approved` | `rejected` *(truyền `pending` hoặc `open` đều trả các phiếu đang chờ duyệt `pending` và `open`)*
- `approval_kind` *(string, optional)*: `b2b_discount` | `receipt_review` | `refund_exception`
- `limit` *(int, optional, default `20`, min `1`, max `100`)*

**Response `200 OK`:**
```json
{
  "items": [
    {
      "id": 1,
      "code": "AP-0001",
      "approval_kind": "b2b_discount",
      "order_code": null,
      "status": "pending",
      "priority": "normal",
      "summary": "Công ty ABC mua 15 bàn phím KB-001 xin giảm 15%",
      "requested_discount_pct": 15,
      "approved_discount_pct": null,
      "reviewer_note": null,
      "reviewed_at": null,
      "comments": [
        {
          "text": "Công ty ABC mua 15 bàn phím KB-001 xin giảm 15%",
          "created_at": "2026-11-24T13:00:00+00:00"
        }
      ],
      "created_at": "2026-11-24T13:00:00+00:00",
      "transfer": null,
      "candidate_transfers": [],
      "candidate_orders": []
    }
  ],
  "total": 1
}
```

### `POST /api/approvals/{code}/approve` & `POST /api/approvals/{code}/reject`

Chủ shop duyệt hoặc từ chối một yêu cầu `AP-xxxx` (khóa dòng `FOR UPDATE`; trả `404` nếu không tồn tại, `409` nếu đã xử lý trước đó):
- Khi duyệt `b2b_discount` gắn với đơn hàng đang ở trạng thái `payment_status = "pending"`, hệ thống tự tính lại `orders.discount` và `orders.total` theo % được duyệt (`Decimal` + `ROUND_HALF_UP`, `order_updated = true`); không sửa đơn đã `paid` (`order_updated = false`).
- Với phiếu chiết khấu tạo trước khi có đơn từ chat, backend lưu phiên và danh sách SKU/số lượng của báo giá. Sau khi duyệt, báo giá lại đúng giỏ hàng trong cùng phiên dùng mức đã duyệt. Khách xác nhận tổng mới ở lượt riêng trước khi backend tạo đơn và VietQR, rồi liên kết phiếu với đơn trong cùng transaction. Phiếu cũ thiếu dữ liệu giỏ hàng hoặc phiên cần được duyệt lại với giỏ hàng xác định.
- Khi duyệt/từ chối `receipt_review` hoặc duyệt `refund_exception` có `order_code`, hệ thống cập nhật trạng thái đơn tương ứng (`order_updated = true`); riêng duyệt `refund_exception` lần đầu trên đơn chưa hủy/hoàn sẽ khóa dòng `Product` (`FOR UPDATE` theo thứ tự SKU) và cộng hoàn tồn kho nguyên tử trong cùng transaction.

**Request body (optional):**
```json
{
  "reviewer_note": "Đã đối chiếu sao kê VCB",
  "approved_discount_pct": 12,
  "assign_order_code": null
}
```
*(Trường `approved_discount_pct` là tùy chọn `1..50`, chỉ dùng khi duyệt `b2b_discount` để chốt % khác với mức khách đề xuất.)*

**Gán giao dịch chưa khớp (`transfer != null`):** khi **duyệt** phiếu giao dịch chưa khớp, bắt buộc truyền `"assign_order_code": "DH-0037"` (chấp nhận `dh0037`, `DH-37`). Hệ thống khóa tuần tự theo đơn, kiểm tra rồi mới ghi:
- `400` nếu thiếu/sai định dạng mã đơn; `404` nếu đơn không tồn tại.
- `409` nếu đơn đã `paid` (tiền chuyển dư → hãy từ chối và hoàn tiền), đơn `cancelled`/`refund_approved`, hoặc **số tiền giao dịch lệch tổng đơn** (chống gán nhầm đơn).
- Thành công: đơn → `payment_status = "paid"` (`created` → `confirmed`), `payment_receipts` của giao dịch chuyển sang `order_code` mới với `risk_status = "valid"`, phiếu nhận `order_code`. Các phiếu `receipt_review` đang chờ của đơn đó (khách báo đã chuyển) được tự động đóng; riêng đơn đang `review_required` do khoản chuyển lệch trước đó thì giữ phiếu cũ mở để hoàn khoản đó.
- **Từ chối** phiếu giao dịch chưa khớp (đã hoàn tiền cho khách) chỉ đóng phiếu, không đụng đơn nào (`assign_order_code` bị bỏ qua).
- Gửi `assign_order_code` khi duyệt một phiếu **không phải** giao dịch chưa khớp → `400` (không âm thầm bỏ qua).
- **Duyệt phiếu "khách báo đã chuyển"** (`receipt_review` gắn đơn) trong khi `candidate_transfers` của nó còn giao dịch chưa khớp **đang chờ** → `409`, chỉ dẫn duyệt phiếu giao dịch đó kèm `assign_order_code` để tiền luôn được gắn vào đơn. Nếu giao dịch đó không phải của đơn này, chủ shop xử lý (từ chối/hoàn tiền) phiếu giao dịch trước rồi mới duyệt phiếu khách.

Phiếu `receipt_review` do Agent tạo khi khách báo đã chuyển mà đơn chưa ghi nhận sẽ kèm `candidate_transfers` = các giao dịch chưa khớp **cùng số tiền** để chủ shop đối chiếu (chỉ trả qua API này, không đưa vào lời thoại hay artifact của khách).

Phiếu giao dịch chưa khớp kèm `candidate_orders` = tối đa 5 đơn **chuyển khoản đang chờ** (`pending`/`created`, không phải COD) có **đúng số tiền**, tạo trong 48 giờ, mới nhất trước — `{order_code, total, created_at, claim_code}`; `claim_code` là phiếu "khách báo đã chuyển" của đơn đó nếu có. Chủ shop gán được ngay mà không cần chờ khách báo. Ngược lại, nếu khách đã báo chuyển **trước** khi tiền về, giao dịch chưa khớp được tự động thêm vào `candidate_transfers` của phiếu khách (kèm bình luận). Đây chỉ là gợi ý: hệ thống không bao giờ tự gán theo số tiền. Khi đọc (`GET /api/approvals` và response duyệt), danh sách gợi ý được làm tươi: chỉ giữ giao dịch có phiếu còn đang chờ và đơn còn `pending`/`created`, đồng thời cập nhật `claim_code` theo phiếu khách hiện có (kể cả phiếu tạo sau thời điểm gợi ý).

**Response `200 OK`:**
```json
{
  "ok": true,
  "approval": {
    "id": 1,
    "code": "AP-0001",
    "approval_kind": "receipt_review",
    "order_code": "DH-0001",
    "status": "approved",
    "priority": "high",
    "summary": "Bill lệch nội dung CK",
    "requested_discount_pct": null,
    "approved_discount_pct": null,
    "reviewer_note": "Đã đối chiếu sao kê VCB",
    "reviewed_at": "2026-11-24T13:05:00+00:00",
    "comments": [],
    "created_at": "2026-11-24T13:00:00+00:00"
  },
  "order_updated": true,
  "message": "Chủ shop đã duyệt yêu cầu AP-0001.",
  "customer_notified_sessions": 1
}
```

**Bot chủ động nhắn khách:** Backend ghi tin nhắn vào phiên đã hiện hoặc tạo phiếu trong một savepoint của transaction quyết định, rồi chép tin vào bộ nhớ LangGraph sau commit. `customer_notified_sessions` là số phiên đã ghi tin thành công. Nếu ghi thông báo lỗi, quyết định vẫn được lưu và có thể gọi lại webhook bên dưới để gửi tin. Dấu `payload.customer_notified_at` giúp mỗi phiếu chỉ nhắn khách **một lần**. Nội dung do Backend soạn, mọi số tiền lấy từ `compute_quote` hoặc tổng đơn trong DB:
- `b2b_discount` duyệt, phiếu giỏ hàng chưa có đơn → báo % đã duyệt + thẻ `approval` (đã duyệt) + thẻ `quote` tính lại với `approval_code` & `approved_discount_pct` ("đưa lại" giá đã giảm, khách nhắn "chốt đơn" để lấy VietQR).
- `b2b_discount` duyệt, phiếu gắn đơn còn chờ thanh toán → thẻ `approval` + `order` (tổng mới) + `qr` (VietQR/trả góp, số tiền mới, có `approval_code`).
- `b2b_discount` từ chối → báo không duyệt được + thẻ `quote` theo giá thường (vẫn giữ chiết khấu sỉ tự động nếu đủ điều kiện).
- `receipt_review` / `refund_exception` → lời báo kết quả cho đơn tương ứng (kèm thẻ `order` khi có).

Ghi chú `reviewer_note` là ghi chú nội bộ, **không** gửi cho khách.

Agent: phiếu `b2b_discount` có `order_code` chỉ được tạo khi đơn đó còn `pending` và chưa `cancelled`/`refund_approved` (ngược lại trả `ORDER_NOT_DISCOUNTABLE`). Một phiếu đang chờ chỉ được gộp thêm yêu cầu từ **cùng phiên chat** (`payload.chat_session_id`); phiên khác luôn tạo phiếu mới nên không kế thừa ghi chú hay % của phiên cũ.

### `POST /api/webhooks/approval-decided`

Webhook cho hệ thống bên ngoài (n8n, bot Zalo/Telegram của chủ shop, cổng nội bộ, job chạy lại) chốt quyết định phiếu `AP-xxxx` hoặc đồng bộ báo khách để bot chủ động nhắn lại (kèm bảng giá / mã VietQR đã giảm giá nếu là ca chiết khấu). Bàn điều hành `/admin` đã tự nhắn khách nên không cần gọi thêm webhook này sau khi bấm duyệt.

- Header: `Authorization: Apikey <APPROVAL_WEBHOOK_API_KEY>` (hoặc `Bearer`). Chưa cấu hình khóa → `503`; sai khóa → `401`.
- Body:
  - Chốt quyết định trực tiếp từ webhook (khi phiếu đang `pending`/`open`): `{"code": "AP-0007", "decision": "approved", "approved_discount_pct": 15, "reviewer_note": "...", "assign_order_code": null}`.
  - Hoặc đồng bộ thông báo cho phiếu đã được chốt trong DB: `{"code": "AP-0007"}`.
- `400` mã sai định dạng hoặc thiếu % chiết khấu khi duyệt sỉ, `404` không tìm thấy phiếu, `409` phiếu chưa được quyết định (khi không gửi `decision`) hoặc xung đột quyết định đã chốt trước đó.

**Response `200 OK`:**
```json
{ "ok": true, "code": "AP-0007", "status": "approved", "order_updated": true, "already_notified": false, "notified_sessions": 1 }
```
Gọi lại lần nữa với cùng quyết định trả `already_notified: true`, `notified_sessions: 0` (idempotent).


---

## 6. Đối soát biến động số dư tự động & Trạng thái thanh toán thời gian thực

### `POST /api/webhooks/sepay`

Nhận Webhook biến động số dư chuẩn SePay (xác thực header `Authorization: Apikey <PAYMENT_WEBHOOK_API_KEY>` bằng `secrets.compare_digest`). Tự động trích xuất mã đơn `DH-xxxx` (chấp nhận cả khi ngân hàng xóa dấu gạch ngang như `DH0012` / `DH 0012` qua NAPAS 247), chèn chống trùng nguyên tử vào `payment_receipts` (`ON CONFLICT (tx_ref) DO NOTHING`) và khóa dòng `Order` (`FOR UPDATE`):
- Tiền vào khớp đúng `Order.total` trên đơn chưa hủy/hoàn → tự động đổi `payment_status = "paid"`, `order_status = "confirmed"` (chuyển sang khâu đóng gói gửi hàng).
- Lệch tiền / chuyển đúp / chuyển vào đơn đã hủy → chuyển `review_required` hoặc tạo phiếu `AP-xxxx` trình chủ shop xử lý.
- Nội dung chuyển khoản không chứa mã đơn hợp lệ hoặc mã đơn không tồn tại (khách ghi sai/thiếu nội dung) → lưu `payment_receipts.risk_status = "unmatched"` và tạo phiếu `AP-xxxx` loại `receipt_review` **không gắn `order_code`** (payload `unmatched_transfer = true`, `transfer = {tx_ref, amount, content, received_at}`) để chủ shop đối chiếu rồi gán vào đúng đơn bằng `assign_order_code`. Phiếu này không bao giờ hiện trong phiên chat của khách.
- Chỉ nhận giao dịch vào đúng `SHOP_ACCOUNT_NO` (so khớp phần chữ số của `accountNumber` / `subAccount`); giao dịch vào tài khoản khác trả `ignored = true`.
- Các giao dịch của cùng một đơn được tuần tự hóa bằng `pg_advisory_xact_lock` trước khi khóa `tickets` → `orders`.
- Khi `payload.id` có mặt cùng `referenceCode`, hệ thống lưu kèm `[REF:<referenceCode>]` vào `payment_receipts.content` để phục vụ đối soát 2 chiều với biên lai Vision.

### `POST /api/chat/stream` — Tool `verify_payment_receipt` (Vision đọc biên lai)

Khi khách gửi ảnh biên lai kèm mã `DH-xxxx`, Agent gọi `verify_payment_receipt(order_code, image_ref)` để trích xuất JSON (`tx_ref`, `amount`, `bank_name`, `receiver_account`, `transfer_time`, `memo`, `status`, `tamper_suspected`) qua Vision LLM, chèn nguyên tử `UNIQUE(tx_ref)` vào `payment_receipts`, phát `order` artifact (và `approval` artifact `AP-xxxx` nếu cần duyệt):
- Biên lai tải lên khớp thông tin đơn sẽ chuyển `review_required` (`risk_status = "pending_bank"`) và mở `AP-xxxx` để Chủ shop đối chiếu, kể cả khi chưa cấu hình SePay. Khi SePay báo có đủ tiền, Backend tự động xác nhận thanh toán và đóng phiếu đang chờ.
- Biên lai mẫu đi kèm repo có thể tự chuyển đơn sang `paid` khi khớp đủ thông tin, đã bật `ALLOW_PAYMENT_SIMULATION=true` và để trống `PAYMENT_WEBHOOK_API_KEY`. Chỉ dùng chế độ này với dữ liệu demo giả lập.
- Các ca rủi ro (`duplicate_tx_ref`, `amount_mismatch`, `memo_mismatch`, `account_mismatch`, `unreadable`, `tampered`, `failed_transfer`) đều chuyển `review_required` và tạo/gộp phiếu `AP-xxxx` (`receipt_review`) trình chủ shop. Ảnh không phải biên lai trả `error = "NOT_A_RECEIPT"` (không đụng đơn).

### `GET /api/orders/{order_code}/payment-status?session_id={session_id}`

Endpoint không chứa PII và gắn chặt với `session_id` sở hữu artifact đơn hàng (chống dò tuần tự `DH-xxxx`) để Frontend kiểm tra nhanh trạng thái thanh toán của đơn vừa tạo và tự động chuyển thẻ `QrBlock` / `OrderCard` sang trạng thái **Đã nhận thanh toán · Đang chuẩn bị giao hàng** ngay khi tiền về.

`total` và `discount` là tổng tiền phải trả và số tiền chiết khấu hiện tại, tính theo VND. Sau khi Chủ shop duyệt chiết khấu, frontend dùng các giá trị mới để cập nhật thẻ đơn và số tiền trong URL VietQR. Khi tải lại lịch sử phiên, backend đồng bộ các thẻ với cùng dữ liệu đơn hàng.

Tin nhắn bot chủ động gửi (xem `§5`) có `"proactive": true` trong `messages[]` của `GET /api/chat/sessions/{session_id}`; frontend nối các tin này vào khung chat khi đang theo dõi phiếu chờ duyệt. Khi phiếu `approval` chuyển sang `approved` hoặc `rejected`, `GET /api/chat/sessions/{session_id}` bổ sung `customer_message` vào thẻ phiếu. Phiếu chiết khấu được duyệt có thể có `approved_discount_pct`. Chat cập nhật thẻ đang chờ trong lúc mở phiên. Với đơn VietQR hoặc trả góp đã được xác minh trong phiên và còn chờ thanh toán, API đặt thẻ `qr` hoặc `vietqr` ngay sau phiếu chiết khấu đã duyệt. Thẻ QR có `approval_code` và dùng tổng hiện tại của đơn. Nếu đã có QR cho đơn trong phiên, API chuyển thẻ đó đến phiếu duyệt và giữ thông tin nhận tiền. Phiếu duyệt chưa gắn đơn không tạo đơn hoặc QR.

**Response `200 OK`:**
```json
{
  "order_code": "DH-0012",
  "order_status": "confirmed",
  "payment_status": "paid",
  "payment_method": "vietqr",
  "total": 1890000,
  "discount": 0,
  "allow_simulation": true
}
```

### `POST /api/orders/{order_code}/simulate-payment`

Giả lập ngân hàng báo có cho môi trường dev/demo (mặc định tắt `allow_payment_simulation = False` trên production, chỉ mở khi `ALLOW_PAYMENT_SIMULATION=true`; yêu cầu `session_id` sở hữu đơn hàng và luôn gán tiền tố `SIM-` cho `tx_ref`). Chạy qua cùng pipeline `reconcile_incoming_transfer` như Webhook thật.

## 7. Tài khoản khách hàng (`/api/auth`)

Đăng nhập bằng **SĐT di động Việt Nam + mật khẩu** (băm `scrypt`, tối thiểu 8 ký tự). Thành công trả token Bearer ký HMAC-SHA256 bằng `AUTH_SECRET`, hạn **30 ngày**, có gắn dấu vân tay của mật khẩu hiện tại (đổi mật khẩu là mọi token cũ hết hiệu lực, kể cả ở luồng chat); Frontend lưu token ở `localStorage` và gửi qua header `Authorization: Bearer <token>`. Không cấu hình `AUTH_SECRET` thì Backend dùng khóa tạm theo tiến trình (mọi token mất hiệu lực khi khởi động lại) — bắt buộc đặt khi deploy. `register`, `login` và `me/password` bị giới hạn `AUTH_RATE_PER_IP` lượt/phút theo IP (mặc định 10, quá giới hạn trả `429` kèm `Retry-After`). Lỗi trả `{"detail": "<tiếng Việt>"}`.

Đối tượng `customer` (dùng chung cho mọi endpoint bên dưới):
```json
{
  "id": 13,
  "name": "Trần Thử Nghiệm",
  "phone": "0938765432",
  "email": "thu.nghiem@example.com",
  "customer_type": "retail",
  "address": "45 Nguyễn Huệ, Quận 1, TP.HCM",
  "company": null,
  "tax_id": null,
  "device": "MacBook Pro M3",
  "created_at": "2026-11-26T17:22:20.102030+00:00"
}
```
*(`address`, `company`, `tax_id`, `device` lưu trong cột JSONB `customers.profile`, cùng khóa với tool `save_customer_profile`.)*

| Endpoint | Body | Kết quả |
| --- | --- | --- |
| `POST /api/auth/register` | `{"name", "phone", "password", "email"?, "address"?}` | `201 {"token", "customer"}`. `409` nếu SĐT đã tồn tại trong `customers` (dù đã đặt mật khẩu hay đã phát sinh hồ sơ qua chat/seed — không tự gắn mật khẩu khi chưa có OTP xác minh chủ SĐT, đồng thời không lộ trạng thái nội bộ của SĐT; có giới hạn số lần thử theo cả IP và SĐT). Các trường chữ được chuẩn hóa một dòng. `422` nếu SĐT/email/mật khẩu sai định dạng. |
| `POST /api/auth/login` | `{"phone", "password"}` | `200 {"token", "customer"}`. `401` "Số điện thoại hoặc mật khẩu chưa đúng." (không tiết lộ SĐT có tồn tại hay không). |
| `GET /api/auth/me` | — | `200 customer`. `401` khi thiếu/sai/hết hạn token. |
| `PATCH /api/auth/me` | Bất kỳ trường nào trong `name`, `email`, `address`, `customer_type` (`retail`/`b2b`), `company`, `tax_id`, `device` | `200 customer`. Chỉ đổi trường được gửi; chuỗi rỗng xóa trường tùy chọn. Không đổi được `phone`. |
| `POST /api/auth/me/password` | `{"current_password", "new_password"}` | `200 {"token", "customer"}` — token mới cho phiên hiện tại, mọi token cũ bị thu hồi. `400` nếu mật khẩu hiện tại sai. |
| `GET /api/auth/me/orders` | — | `200 {"items": [order]}` — tối đa 20 đơn mới nhất gắn với khách: `order_code`, `items[]` (`sku`, `name`, `qty`, `unit_price`, `line_total`), `subtotal`, `discount`, `total`, `payment_method`, `installment_months`, `payment_status`, `order_status`, `shipping_address`, `created_at`. |
| `GET /api/auth/me/sessions` | — | `200 {"items": [session]}` — tối đa 20 phiên chat gắn với tài khoản (mới nhất trước), bỏ phiên chưa có tin nhắn: `session_id`, `title` (tin đầu của khách, cắt gọn), `last_message` (câu trả lời gần nhất), `turn_count`, `order_codes[]` (mã `DH-xxxx` xuất hiện trong phiên), `updated_at`. Trang `/tai-khoan` dùng để mở lại đúng lịch sử qua `GET /api/chat/sessions/{session_id}`. |

Các tool `save_customer_profile` và `create_order_with_qr` của Agent không ghi đè, không gắn đơn mới và không trả hồ sơ/mã đơn của SĐT đã có tài khoản bảo vệ bằng mật khẩu, trừ khi người đang chat đăng nhập đúng tài khoản đó (trả `ACCOUNT_PROTECTED`).

Đăng xuất chỉ cần xóa token ở Frontend (token là stateless); Frontend đồng thời mở `session_id` chat mới để người dùng sau trên cùng thiết bị không thấy hội thoại cũ.

---

## 8. Bàn điều hành Chủ shop (`/api/admin` & `/admin`)

Nhóm endpoint tách biệt hoàn toàn với tài khoản khách hàng (`§7`): sử dụng Bearer token phiên bản `v2_owner` gắn với `OWNER_USERNAME` / `OWNER_PASSWORD` (băm tag bảo mật, thu hồi ngay khi đổi `OWNER_PASSWORD`). Nếu gửi token khách hàng (`v2.<id>...`) vào `/api/admin/*`, Backend trả **`403`** (`"Tài khoản khách hàng không có quyền truy cập bàn điều hành Chủ shop."`); thiếu hoặc sai token trả **`401`**.

| Endpoint | Bảo vệ | Chức năng & Kết quả |
| --- | --- | --- |
| `GET /api/admin/auth/config` | Công khai | Trả `{demo_login_enabled, owner_name, owner_username_hint}` (`demo_login_enabled=true` chỉ khi `ALLOW_OWNER_DEMO_LOGIN=true` **và** chưa cấu hình `OWNER_PASSWORD`; `owner_username_hint` chỉ hiện khi `demo_login_enabled=true`). |
| `POST /api/admin/auth/login` | Rate-limit IP (`AUTH_RATE_PER_IP`) | Body `{username, password}` → `200 {token, owner}` khi khớp thông tin đã cấu hình. Khi thiếu `OWNER_PASSWORD` hoặc đăng nhập sai, trả `401`. |
| `POST /api/admin/auth/demo` | Rate-limit IP | Khi `ALLOW_OWNER_DEMO_LOGIN=true` và chưa đặt `OWNER_PASSWORD`, cấp nhanh token Chủ shop (`auth_mode="demo"`) cho Ban Giám Khảo. Mặc định tắt và trả `403`. Token demo bị từ chối khi chế độ này tắt. |
| `GET /api/admin/me` | `require_owner` | Trả thông tin Chủ shop đang đăng nhập `{username, name, auth_mode}`. |
| `GET /api/admin/overview` | `require_owner` | Tổng hợp thời gian thực theo **số nguyên VND** ở Backend: số ca chờ duyệt theo từng loại, `unmatched_transfers_count`, `paid_revenue_vnd`, `pending_revenue_vnd`, thống kê tồn kho, phiếu bảo hành mở và tỷ lệ 5 Khiên Guardrails (`passed`, `retried`, `blocked`, `avg_latency_ms`). |
| `GET /api/admin/approvals` | `require_owner` | Danh sách `AP-xxxx` kèm `order_context` (bao gồm `preview_discount_vnd` / `preview_total_vnd` tính bằng `Decimal` ở Backend) và `receipt_context` (`image_url`, `receipt_risk`, `risk_reason`, `extracted` OCR, `ledger_rows` từ `payment_receipts`). |
| `GET /api/admin/approvals/{code}/preview-discount?pct=1..50` | `require_owner` | Tính trước tiền giảm & tổng mới bằng `Decimal` cho `b2b_discount` trước khi Chủ shop bấm Duyệt (`BR-01`). |
| `POST /api/admin/approvals/{code}/approve` & `/reject` | `require_owner` | Ủy quyền cùng giao dịch `FOR UPDATE` của `§5` (duyệt sỉ B2B tính lại tổng đơn, gán giao dịch chưa khớp bằng `assign_order_code`, hoàn tiền cộng hoàn tồn kho). |
| `GET /api/admin/orders` | `require_owner` | Danh sách đơn `DH-xxxx` (lọc `payment_status`, tìm kiếm `q`) kèm sổ phụ `payment_receipts`. Khi lọc `payment_status`, đơn `cancelled`/`refund_approved` bị loại để khớp số đếm của `GET /api/admin/overview`. |
| `GET /api/admin/inventory` | `require_owner` | Tồn kho SKU sắp xếp cạn kho trước (`stock_filter`: `all \| alert \| out_of_stock \| low_stock`), kèm gợi ý thay thế `replacements` còn hàng: ưu tiên cạnh `REPLACES` từ `kb_edges`, nếu không có thì tối đa 2 sản phẩm cùng nhóm còn hàng (tồn > 5) có giá gần nhất. |
| `GET /api/admin/tickets` & `PATCH /api/admin/tickets/{code}` | `require_owner` | Theo dõi & cập nhật trạng thái phiếu bảo hành `BH-xxxx` (`open \| in_progress \| resolved \| closed`) + ghi chú Chủ shop (khóa dòng `FOR UPDATE`). |
| `POST /api/admin/assistant` | `require_owner` | Trợ lý số liệu: body `{"question": "Doanh thu quý này"}` (≤ 500 ký tự). Backend nhận diện `intent` (`revenue \| top_selling \| overstock \| low_stock \| overview \| help`) và kỳ `period` (`day \| week \| month \| quarter \| year`, giờ Việt Nam, "trước" = kỳ liền trước), trả `answer` (markdown), `period_label`, `metrics[]` (`label, value, unit: vnd\|count, change_pct`), `table` (`columns, rows`), `series[]` (`label, value`) và `suggestions[]`. Doanh thu chỉ tính đơn `paid` không `cancelled`/`refund_approved`; câu hỏi nhắc "trạng thái thanh toán"/"chờ thanh toán"/"công nợ" được thêm bảng tách số đơn và giá trị theo đã thanh toán · chờ thanh toán · chờ rà soát; mọi số tính bằng số nguyên VND tại Backend, không qua LLM. |
| `GET /api/admin/traces` | `require_owner` | Lịch sử các phiên chat kèm `stage`, `slots`, lượt user (có `image_url`), `tools`, `latency_ms`, `model` (model LLM thật sự trả lời lượt, null nếu không rõ), kết quả 5 Khiên Guardrails và `artifacts` (`only_flagged=true` lọc riêng phiên có lượt vướng Guardrail: bị chặn hoặc phải tự sửa). |

Trợ lý số liệu dùng ngày tạo đơn theo giờ Việt Nam cho báo cáo đơn đã thanh toán.
Hỗ trợ kỳ tương đối, tháng hoặc quý có số và năm cụ thể. Yêu cầu so sánh hai kỳ cùng loại
dùng đúng cả hai kỳ được nêu. Có thể hỏi tồn kho một SKU và kết hợp doanh thu với top bán chạy.
Kết quả kết hợp dùng `intent="overview"` với doanh thu trong `metrics` và top bán chạy
trong `table`. Cột **Giá trị trước chiết khấu** của top bán chạy dùng tổng giá từng dòng hàng
trước giảm giá. Tổng doanh thu dùng số tiền sau chiết khấu của đơn.
