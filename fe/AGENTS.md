<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

## Quy ước Frontend TechDesk (`fe/`)
- **Stack:** Next.js `16.4.6` (App Router), React 19, TypeScript strict, Tailwind CSS 4, `pnpm`.
- **UI library:** `shadcn/ui` style `base-nova` xây trên **Base UI (`@base-ui/react`)**, **không phải Radix** (`fe/components.json`). Component nền nằm trong `fe/src/components/ui/`; thêm component mới bằng `pnpm dlx shadcn@latest add <name>`.
- **Cấu trúc chat:** component nghiệp vụ nằm trong `fe/src/components/chat/` (`Composer.tsx`, `MessageList.tsx`, `ProductCards.tsx`, `QuoteTable.tsx`, `ToolChips.tsx`); trang chat tại `fe/src/app/chat/page.tsx` (nhận `?q=` để gửi sẵn câu hỏi từ cửa hàng).
- **Storefront:** route group `fe/src/app/(store)/` (`/`, `/san-pham`, `/san-pham/[sku]`), component trong `fe/src/components/store/`. Hiệu ứng dùng `motion/react` + CSS trong `globals.css` (token `--ease-out`, `--ease-in-out`, `--ease-drawer`); luôn tôn trọng `prefers-reduced-motion`. FE chỉ hiển thị giá từ API, không tự cộng tổng tiền.
- **Chủ đề sáng/tối:** token màu dùng chung trong `globals.css` (`:root` = sáng, `html.dark` = tối, `.theme-dark` = "đảo tối" cho một khối). Không viết màu cứng `white/black/#hex` cho nền/chữ; dùng `var(--surface)`, `var(--ink)`, `rgb(var(--tint)/0.05)`… Đổi chủ đề qua `setTheme` trong `fe/src/lib/theme.ts`.
- **Khung chat nổi:** logic phiên chat nằm ở `fe/src/components/chat/use-chat-session.ts` (dùng chung cho `/chat` và `ChatWidget`). Trên cửa hàng, mọi link tới `/chat?q=` được `ChatWidget` chặn để mở khung chat tại chỗ; gắn `data-full-chat` nếu muốn mở trang chat đầy đủ.
- **Tài khoản khách:** trạng thái đăng nhập ở `fe/src/lib/auth.ts` (`useAuth`, `auth.login/register/logout/updateProfile`), token Bearer ở `fe/src/lib/auth-token.ts` và được `streamChat` tự gửi để trợ lý AI nhận hồ sơ. Trang `/dang-nhap`, `/dang-ky`, `/tai-khoan` dùng ô nhập chung trong `fe/src/components/store/form-fields.tsx`.
- **Kiểu dữ liệu & SSE:** định nghĩa kiểu dùng chung tại `fe/src/lib/types.ts`, bộ đọc luồng SSE tại `fe/src/lib/sse.ts`. Biến môi trường gọi API là `NEXT_PUBLIC_API_BASE_URL` (mặc định local `http://localhost:4000` khớp `encore run`, mẫu tại `fe/.env.example`).
- **Quy tắc ESLint quan trọng:** rule `react-hooks/set-state-in-effect` cấm gọi `setState` trực tiếp trong `useEffect` — dùng `useRef` hoặc giá trị dẫn xuất (xem cách quản lý `sessionIdRef` trong `fe/src/app/page.tsx`).
- **Kiểm tra trước khi mở PR (đủ 4 lệnh):** `pnpm exec next typegen` (sinh type route Next 16) → `pnpm lint` → `pnpm exec tsc --noEmit` → `pnpm build`.
- **Trải nghiệm người dùng:** toàn bộ copy hiển thị bằng tiếng Việt, đảm bảo responsive trên màn hình mobile.
