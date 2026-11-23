---
name: fe-chat-ui
description: >-
  Guides building and updating the Next.js 16 chat UI, artifact cards, upload controls,
  and quick-scenario buttons in fe/. Use when working on Frontend UI issues (#7 FE upload,
  #10 chat UI polish, #11 quick scenarios, #14 inspector) or fixing React/Tailwind/shadcn bugs
  (làm UI chat, sửa frontend, thêm card artifact, nút kịch bản nhanh).
---

# Phát triển giao diện Chat Frontend (`fe/`)

## Đọc trước khi code
- Đọc `fe/AGENTS.md` (lưu ý Next.js `16.4.6` có breaking changes so với bản cũ; tra `fe/node_modules/next/dist/docs/` hoặc MCP `context7` khi không chắc API).
- Kiểm tra cấu trúc hiện có:
  - Trang chính & state phiên: `fe/src/app/page.tsx`
  - Thành phần chat: `fe/src/components/chat/Composer.tsx`, `MessageList.tsx`, `ProductCards.tsx`, `QuoteTable.tsx`, `ToolChips.tsx`
  - Kiểu dữ liệu & SSE: `fe/src/lib/types.ts`, `fe/src/lib/sse.ts`
  - shadcn/ui nền (style `base-nova`, dựa trên `@base-ui/react`, **không phải Radix**): `fe/src/components/ui/`

## Quy trình từng bước

1. **Dùng lại component nền có sẵn:**
   - Ưu tiên dùng `Button`, `Input`, `Card`, `Badge`, `ScrollArea` trong `fe/src/components/ui/` và icon `lucide-react`.
   - Cần thêm component shadcn mới, chạy trong `fe/`:
     ```bash
     pnpm dlx shadcn@latest add <component>
     ```
   - Giữ màu nhấn thương hiệu `#A50064` và nền sáng `bg-slate-50` / `bg-white` nhất quán với các card hiện có.

2. **Thêm card artifact hoặc trạng thái mới:**
   - Khai báo/đồng bộ type trong `fe/src/lib/types.ts` trước (xem skill `api-sse-contract`).
   - Đặt component mới trong `fe/src/components/chat/` và gắn vào `ArtifactRenderer` ở `fe/src/components/chat/MessageList.tsx`.
   - Hiển thị tiền VND bằng `.toLocaleString("vi-VN")` kèm ký hiệu `₫`.

3. **Tránh các lỗi thường gặp ở Next.js 16 + ESLint 9:**
   - Không gọi `setState` đồng bộ trong `useEffect` (sẽ bị lỗi `react-hooks/set-state-in-effect`). Dùng `useRef` (như `sessionIdRef` ở `fe/src/app/page.tsx`) hoặc tính toán trực tiếp khi render.
   - Khi đang `isStreaming`, vô hiệu hóa nút gửi và các nút kịch bản nhanh để tránh gửi đè lượt.
   - Đảm bảo giao diện hoạt động tốt trên mobile (`grid-cols-1 sm:grid-cols-2`, bảng bọc `overflow-x-auto`, văn bản `whitespace-pre-wrap`).

4. **Kiểm tra trực quan trên trình duyệt:**
   - Đảm bảo Docker stack đang chạy (`http://localhost:8000/health` ok) và chạy `pnpm dev` trong `fe/`.
   - Mở `http://localhost:3000` (có thể dùng trình duyệt tích hợp của Antigravity) để kiểm tra cả màn hình desktop và mobile, thử gửi câu hỏi và xem thẻ artifact/chip tool.

## Kiểm tra bắt buộc
Chạy đủ 4 lệnh trong `fe/` (khớp job `fe` trên CI):
```bash
cd fe
pnpm exec next typegen
pnpm lint
pnpm exec tsc --noEmit
pnpm build
```
