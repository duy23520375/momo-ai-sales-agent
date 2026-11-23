---
name: security-and-guardrails
description: >-
  Enforces application security, anti-fraud receipt verification, customer privacy checks, safe
  image uploads, secret hygiene, and rate-limit/CORS hardening for TechDesk (issues #4, #5, #6,
  #7, #12, #15). Use when handling user uploads, payment receipts, order lookups, CORS, or secrets
  (bảo mật, chống bill giả, tx_ref, upload ảnh an toàn, xác thực SĐT, CORS, rate limit).
---

# Bảo mật, Chống gian lận & Kiểm duyệt (`be/`)

## 1. Bí mật & Cấu hình (`be/app/config.py`)
- Mọi API key (`GLM_API_KEY`, `GOOGLE_API_KEY`, `LANGFUSE_*`) chỉ đọc qua `settings` (`Settings`) từ `.env` hoặc biến môi trường deploy — không hardcode, không commit `.env`.
- Không in key/token ra log hoặc trả nguyên stacktrace/cấu hình nội bộ trong event SSE `error` ở `be/app/api/chat.py`.

## 2. Xác thực đơn hàng & Bảo vệ dữ liệu khách (`#5`)
- Trong `verify_and_lookup_order` (`be/app/agent/tools/aftersale.py`): **bắt buộc** khớp cả `order_code` (`DH-xxxx`) lẫn `phone` chủ đơn (chuẩn hóa SĐT VN trước khi so). Sai hoặc thiếu SĐT thì từ chối lịch sự, không trả địa chỉ/chi tiết đơn.

## 3. Chống gian lận thanh toán (`#4`, `#6`)
- Model `PaymentReceipt` (`be/app/models.py`) có ràng buộc `unique=True` trên `tx_ref`:
  - `verify_payment_receipt` (`be/app/agent/tools/payments.py`) phải đối chiếu số tiền với `Order.total` và nội dung chuyển khoản với `order_code`.
  - Nếu `tx_ref` đã tồn tại, thiếu thông tin, sai số tiền hoặc ảnh mờ → không đánh dấu đã thanh toán; lưu trạng thái cảnh báo và định tuyến sang `request_owner_approval` (`be/app/agent/tools/approvals.py`).
  - `check_action_claims` trong `be/app/guardrails/checks.py` chỉ cho phép xác nhận thanh toán thành công khi tool trả `risk_status == "valid"`.

## 4. Upload ảnh an toàn (`#4`, `#7`)
- Giới hạn dung lượng tối đa (ví dụ `<= 5 MB`), chỉ chấp nhận đúng MIME và kiểm tra magic bytes thực tế (`image/png`, `image/jpeg`, `image/webp`).
- Không dùng tên file do client gửi để tạo đường dẫn lưu file; luôn sinh tên file ngẫu nhiên (`uuid4().hex`) trong thư mục cách ly an toàn để tránh path traversal.

## 5. Bảo vệ API khi public (`#12`, `#15`)
- `CORSMiddleware` trong `be/app/main.py` đọc `settings.cors_origins` (từ `CORS_ORIGINS`): trên môi trường thật phải liệt kê chính xác domain Frontend Vercel, không đặt `*`.
- Giữ giới hạn độ dài input (`ChatRequest` trong `be/app/schemas.py`) và bổ sung rate-limit theo IP/session cho `/api/chat/stream` và endpoint upload ảnh.

## Kiểm tra
```bash
cd be && uv run ruff check . && uv run pytest -q
```
Kiểm tra `be/tests/test_guardrails.py` và bổ sung test cho các ca từ chối (sai SĐT, trùng `tx_ref`, sai tiền, file quá cỡ/sai định dạng). Trước khi commit, chạy `git diff --cached` kiểm tra không lộ secret.
