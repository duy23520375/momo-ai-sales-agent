# Migration Encore.go + Eino — K7 · Staging, cutover và rollback (runbook)

> Agent đã chuẩn bị đủ công cụ; **mọi bước đổi upstream, webhook và đụng dữ liệu thật do chủ repo
> `@duy23520375` quyết định và thực hiện** (§01, §15). Không chạy các bước này trên production khi
> chưa có người trực theo dõi.

## 0. Điều kiện vào K7

- [ ] Merge PR migration; CI `be-go` xanh (gồm `-race`).
- [ ] Đọc và chấp nhận D14–D24 ([K2-K6-port.md](./K2-K6-port.md)).
- [ ] Có key GLM/Gemini cho staging (khác production) và DB staging clone.

## 1. Build và chạy Go trên staging

```powershell
cd be-go
# Nếu dùng domain khác ngoài localhost / https://techdesk-kappa.vercel.app, chép infra.prod.example.json -> infra.prod.json rồi truyền --config:
encore build docker --config infra.prod.json techdesk-go:<sha>   # ~2–3 phút, image ~130 MB, lắng nghe :8080
docker compose --profile go up -d be-go                          # dịch vụ be-go: cổng 8002, profile go (không ảnh hưởng stack cũ)
curl.exe -s http://127.0.0.1:8002/health
```

Đã thử image `techdesk-go:k6` (build 98 s, 193 MB) ở `TECHDESK_PROFILE=prod`: `/health` ok, `/api/_spike/*` 404,
catalog, chat SSE, upload → tải lại ảnh, CORS (origin lạ không nhận header, `localhost:3000` được phép) đều đúng.
Image là distroless (không có shell). Ảnh mẫu `be/data/test_images` vào container qua bind mount; nếu Docker
Desktop không chia sẻ thư mục đó (mount rỗng → `sample:*` trả 404) thì chép ảnh mẫu vào volume.

Biến môi trường (chỉ tên, giá trị nằm ở secret store):

| Nhóm | Biến | Ghi chú cho Go |
| --- | --- | --- |
| DB/Embedder | `DATABASE_URL`, `EMBEDDER_URL`, `EMBED_DIM` | Chấp nhận cả `postgresql+asyncpg://`; host chứa `pooler.` (Neon, Supabase) tự dùng simple protocol |
| LLM | `LLM_MODE`, `GLM_*`, `GOOGLE_API_KEY`, `GEMINI_MODEL`, `LLM_TIMEOUT_SECONDS`, `VISION_TIMEOUT_SECONDS`, `LLM_MAX_RETRIES` | `GLM_VISION_BACKUP_MODEL` mặc định `glm-4.6v` |
| Danh tính | `AUTH_SECRET`, `OWNER_USERNAME`, `OWNER_PASSWORD`, `ALLOW_OWNER_DEMO_LOGIN`, `DEMO_ACCESS_CODE`, `FORWARDED_ALLOW_IPS`, `*_RATE_*` | **`AUTH_SECRET` phải giống Python** để token cũ còn hiệu lực |
| Tiền/upload | `PAYMENT_WEBHOOK_API_KEY`, `APPROVAL_WEBHOOK_API_KEY`, `SHOP_*`, `ALLOW_DEMO_VIETQR`, `ALLOW_PAYMENT_SIMULATION`, `UPLOAD_DIR`, `TECHDESK_BE_DIR` | `UPLOAD_DIR` trỏ **cùng ổ lưu trữ bền** với Python để ảnh cũ còn đọc được |
| Go | `TECHDESK_PROFILE=prod` (mặc định) | Các route `/api/_spike/*` tự khóa cứng (404); chỉ mở khi đặt đồng thời `TECHDESK_PROFILE=test` (hoặc `spike`) **và** `ALLOW_SPIKE_ROUTES=true` |
| CORS | `be-go/encore.app` / `infra.prod.example.json` | `encore.app` chỉ mở `http://localhost:*`, `http://127.0.0.1:*` và đúng `https://techdesk-kappa.vercel.app` (không mở `*.vercel.app` vì mọi site trên Vercel đều khớp); với domain khác hãy truyền `--config infra.prod.json` khi chạy `encore build docker` |

## 2. Kiểm tra trên staging (trước khi nhận traffic)

1. `be-go/testdata/parity/run_all.ps1` với Python và Go cùng trỏ DB staging clone (chỉ DB clone).
2. FE staging trỏ `NEXT_PUBLIC_API_BASE_URL` sang Go; chạy `/design-review` (375/768/1440) cho trang chủ, sản phẩm, chat, tài khoản, `/admin`.
3. LLM thật: ≥ 30 lượt mỗi biến thể (Python vs Go, cùng model/prompt/data), ghi p50/p95 SSE frame đầu, tổng lượt, từng tool. Ngưỡng: p95 Go ≤ 1,1 × Python.
4. Webhook sandbox: SePay test → `/api/webhooks/sepay`; n8n/bot → `/api/webhooks/approval-decided`; gửi lại cùng giao dịch phải trả `duplicate`.
5. Diễn tập backup/restore DB clone; kill container Go giữa lượt chat → lịch sử và đơn nhất quán, không đơn/tx trùng.

## 3. Cutover (cửa sổ ít traffic)

1. Ghim image Python và Go (`sha`), ghi lại SHA config đã bỏ secret.
2. Backup DB; xác nhận Alembic head `0004_perf_indexes` (Go **không** chạy migration).
3. Tạm dừng nhận chat/thanh toán mới (bật `DEMO_ACCESS_CODE` tạm hoặc trang bảo trì); đợi request đang chạy xong.
4. Đổi **một upstream duy nhất** sang Go: biến `NEXT_PUBLIC_API_BASE_URL` (Vercel) hoặc reverse proxy; đổi URL webhook SePay/approval nếu khác host. Xác nhận chỉ còn **một writer**.
5. Smoke theo thứ tự: `/health` → đăng nhập khách + Chủ shop → catalog → chat (tư vấn, báo giá, chốt đơn COD nhỏ) → webhook sandbox → duyệt phiếu ở `/admin`.
6. Theo dõi 30–60 phút: 5xx, SSE lỗi/treo, độ trễ, `payment_status`, tồn kho, `tx_ref` trùng.

## 4. Điều kiện dừng và rollback

Rollback **ngay** nếu: sai tiền/quyền/tồn kho hoặc nghi tác dụng phụ trùng; ≥ 1% 5xx hay lỗi SSE trong
5 phút có ≥ 100 request; p95 > 2× baseline 10 phút; smoke hỏng 2 lần liên tiếp (traffic demo thấp).

1. Dừng ghi từ Go (đổi upstream + webhook về Python), xác nhận không còn hai writer.
2. Giữ nguyên giao dịch Go đã commit (schema không đổi, Python đọc được). Đối soát theo `tx_ref`/`payment_status`.
3. Phiên chat có lượt do Go trả lời: Python đọc lịch sử bình thường; trí nhớ LangGraph không có lượt Go
   ⇒ phiên đang chốt dở cần khách xác nhận lại (chấp nhận theo §07).
4. Chỉ khôi phục backup khi có quyết định sự cố riêng (mất bản ghi sau thời điểm backup).

## 5. K8 · Sau khi ổn định

- Theo dõi theo thời gian chủ repo chốt; đóng cửa sổ rollback rồi mới gỡ `be/` khỏi runtime (PR riêng).
- Port các cải tiến sau baseline (PR #50…) vào Go ở PR riêng, kèm golden test.
- Cân nhắc chuyển migration DB sang Go/Encore (`sqldb`) — PR riêng, thử trên DB mới và DB có dữ liệu.
- Gỡ route `/api/_spike/*` và `scriptedModel` khi không cần đối chiếu nữa.
