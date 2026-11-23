---
name: api-sse-contract
description: >-
  Synchronizes REST endpoints, SSE stream events, and UI artifacts between FastAPI Backend,
  Next.js Frontend types, and docs/API_CONTRACT.md. Use when adding or changing API payloads,
  SSE events, or chat artifacts (sửa API, SSE, thêm artifact, đồng bộ contract FE BE).
---

# Đồng bộ Hợp đồng API & SSE (`be/` ↔ `fe/` ↔ `docs/API_CONTRACT.md`)

Mọi PR thay đổi endpoint, request/response, SSE event hoặc cấu trúc `artifact` **bắt buộc** cập nhật đồng bộ cả 3 nơi trong cùng một PR.

## Luồng SSE & Artifact thực tế trong code

Endpoint `POST /api/chat/stream` tại `be/app/api/chat.py` (request schema `ChatRequest` trong `be/app/schemas.py`) phát 7 loại event:
1. `session`: `{"session_id": "...", "turn_id": "..."}`
2. `tool_start`: `{"name": "...", "args": {...}}`
3. `tool_end`: `{"name": "...", "ok": true|false, "summary": "..."}`
4. `guardrail`: `{"passed": true|false, "violations": [...], "retried": true|false}`
5. `message`: `{"text": "...", "artifacts": [...]}` *(chỉ phát sau khi node `guardrail` hoàn tất — không stream token thô từ LLM)*
6. `error`: `{"message": "..."}` *(khi có exception)*
7. `done`: `{}`

**Đường đi của một `artifact`:**
- Tool trả về `{"ok": True, ..., "artifact": {"type": "...", ...}}`.
- Trong `be/app/api/chat.py`, khi node `tools` xong và `ok` là `True`, `output.get("artifact")` được gom vào `turn_artifacts` và đính kèm trong event `message`.
- `fe/src/lib/sse.ts` (`streamChat`) parse từng block SSE (đã chuẩn hóa `\r\n` → `\n`).
- `fe/src/app/page.tsx` lưu `artifacts` vào `ChatMessageItem`.
- `ArtifactRenderer` trong `fe/src/components/chat/MessageList.tsx` chọn component render theo `artifact.type`.

Các loại `ChatArtifact` hiện có trong `fe/src/lib/types.ts`:
- `ProductsArtifact` (`type: "products"`) → `ProductCards`
- `QuoteArtifact` (`type: "quote"`) → `QuoteTable`
- `QrArtifact` (`type: "qr"`) → `QrBlock`

## Checklist thêm loại `artifact` hoặc trường mới

1. **Backend:**
   - Trả `artifact` đúng schema từ tool trong `be/app/agent/tools/`.
   - Cập nhật `be/app/schemas.py` nếu mở rộng `ChatRequest` (vd thêm `image_ref` ở issue `#7`) và `_summarize_tool_output` trong `be/app/api/chat.py` nếu cần.
2. **Frontend types:**
   - Khai báo interface mới trong `fe/src/lib/types.ts` và thêm vào union `ChatArtifact` (hoặc `SseEvent`).
   - Cập nhật `fe/src/lib/sse.ts` và `fe/src/app/page.tsx` nếu thay đổi request body hoặc thêm event mới.
3. **Frontend UI:**
   - Tạo component render trong `fe/src/components/chat/` và nối nhánh trong `ArtifactRenderer` tại `fe/src/components/chat/MessageList.tsx`.
4. **Tài liệu:**
   - Cập nhật đầy đủ payload mẫu và bảng mô tả trong `docs/API_CONTRACT.md`.

## Kiểm tra
```bash
cd be && uv run ruff check . && uv run pytest -q
cd ../fe && pnpm exec next typegen && pnpm lint && pnpm exec tsc --noEmit && pnpm build
```
Kiểm tra thêm luồng SSE thật bằng `.agents/skills/local-dev-smoke/scripts/smoke.ps1`.
