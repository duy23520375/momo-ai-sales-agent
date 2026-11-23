---
name: implement-agent-tool
description: >-
  Guides implementing or updating a LangGraph business tool in TechDesk Backend
  (issues #2-#6: save_customer_profile, create_order_with_qr, verify_payment_receipt,
  verify_and_lookup_order, upsert_support_ticket, request_owner_approval).
  Use when implementing a tool stub, adding tool logic/DB transactions, or fixing tool behavior
  (hiện thực tool, sửa tool AI, làm issue #2 #3 #4 #5 #6).
---

# Hiện thực Tool nghiệp vụ cho Agent (`be/app/agent/tools/`)

## Quy trình từng bước

1. **Đọc yêu cầu của Issue trước khi code:**
   ```bash
   gh issue view <N>
   ```
   Kiểm tra bảng model liên quan trong `be/app/models.py` và trạng thái tool ở `docs/PLAN.md` (§8).

2. **Mở đúng file stub & giữ nguyên tên hàm:**
   - `be/app/agent/tools/customer.py` → `save_customer_profile` (`#2`)
   - `be/app/agent/tools/orders.py` → `create_order_with_qr` (`#3`)
   - `be/app/agent/tools/payments.py` → `verify_payment_receipt` (`#4`)
   - `be/app/agent/tools/aftersale.py` → `verify_and_lookup_order`, `upsert_support_ticket` (`#5`)
   - `be/app/agent/tools/approvals.py` → `request_owner_approval` (`#6`)

   Tất cả 9 tool đã đăng ký sẵn trong `ALL_TOOLS` và `TOOLS_BY_NAME` tại `be/app/agent/tools/__init__.py`. Nếu thêm tool hoàn toàn mới, phải đăng ký vào `ALL_TOOLS`.

3. **Viết chữ ký hàm & docstring rõ ràng:**
   - Dùng type annotation đầy đủ hoặc Pydantic `BaseModel` (xem mẫu `QuoteItem` trong `be/app/agent/tools/pricing.py`).
   - Docstring tiếng Việt ngắn, nêu rõ điều kiện gọi (LLM dựa trực tiếp vào docstring và `be/app/agent/prompts.py` để quyết định gọi tool).

4. **Truy cập DB & giao dịch an toàn:**
   - Mở phiên bằng `async with SessionLocal() as session:` từ `be/app/db.py`.
   - Tính tiền, chiết khấu, trả góp bằng `compute_quote` (`be/app/services/pricing_core.py`) — không tin tổng tiền do LLM truyền lên.
   - Sinh URL VietQR bằng `build_vietqr_url` (`be/app/services/vietqr.py`) với thông tin tài khoản từ `settings` (`be/app/config.py`).
   - Khi trừ tồn kho (`create_order_with_qr`): chạy trong `async with session.begin():` và khóa dòng sản phẩm bằng `.with_for_update()` trước khi kiểm tra và trừ `Product.stock`; thiếu kho thì rollback và trả lỗi rõ ràng.

5. **Tuân thủ chuẩn trả về & Guardrails:**
   - Thành công: `{"ok": True, ..., "artifact": {...}}` (khóa `"artifact"` là tùy chọn, nếu có phải đúng schema trong `docs/API_CONTRACT.md`).
   - Lỗi nghiệp vụ: `{"ok": False, "error": "<MÃ_LỖI>", "message": "<giải thích tiếng Việt>"}`. Không để exception thoát ra ngoài graph.
   - Mọi mã `DH-xxxx`, `BH-xxxx`, `AP-xxxx` và số tiền trả cho khách **bắt buộc** xuất hiện trong dict trả về của tool để pass `check_action_claims` và `check_amounts_grounded` trong `be/app/guardrails/checks.py`.
   - Với `verify_payment_receipt`, trả khóa `"risk_status": "valid"` khi hợp lệ (khớp điều kiện trong `check_action_claims`).

6. **Cập nhật hiển thị tóm tắt & tài liệu:**
   - Kiểm tra `_summarize_tool_output` trong `be/app/api/chat.py` để chip `tool_end` hiển thị tóm tắt dễ đọc (ví dụ mã đơn, mã phiếu hoặc tổng tiền).
   - Cập nhật dòng của tool trong `docs/PLAN.md` (§8) từ `🚧` sang `✅`.
   - Nếu thêm loại `artifact` mới, làm theo skill `api-sse-contract` để đồng bộ `docs/API_CONTRACT.md` và `fe/src/lib/types.ts`.

7. **Viết unit test offline:**
   - Tách logic thuần (validate SĐT, sinh mã, kiểm tra điều kiện, tính giá) ra helper/service như `be/app/services/pricing_core.py` để viết test nhanh không cần DB thật (xem `be/tests/test_pricing.py` và `be/tests/test_mock_agent.py`).

## Kiểm tra
```bash
cd be
uv run ruff check .
uv run pytest -q
```
Sau đó chạy smoke script tại `.agents/skills/local-dev-smoke/scripts/smoke.ps1` (hoặc `.sh`) để đảm bảo backend khởi động và stream SSE bình thường.
