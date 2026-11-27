---
description: Chụp màn hình storefront TechDesk, tự review như senior designer và sửa lặp lại
argument-hint: [trang hoặc URL cần review, ví dụ "trang chủ" hoặc /san-pham/KB-001]
---

Thực hiện vòng lặp design review cho: $ARGUMENTS
(nếu trống thì review trang chủ http://localhost:3000/)

Các trang của TechDesk: `/` (trang chủ), `/san-pham` (danh mục), `/san-pham/KB-001` (chi tiết),
`/chat` (trợ lý AI — giao diện sáng riêng, chỉ review khi được nhắc tới).

## Chuẩn bị
1. Kiểm tra backend: `curl.exe -s http://localhost:8000/health`. Nếu lỗi, báo người dùng chạy
   `docker compose up -d` (không tự seed lại DB — seed xóa toàn bộ dữ liệu).
2. Kiểm tra web: mở http://localhost:3000. Nếu chưa chạy, chạy `pnpm dev` trong thư mục `fe/`
   ở chế độ nền. Nếu sửa `fe/src/app/globals.css` mà ảnh chụp không đổi, server dev đang giữ
   CSS cũ: chạm nhẹ file CSS một lần hoặc nhờ người dùng chạy lại `pnpm dev`.
3. Đọc `fe/AGENTS.md` và token trong `fe/src/app/globals.css` (khối `.store`) trước khi sửa.

## Quy trình — lặp tối đa 3 vòng
1. Dùng Playwright MCP mở trang, cuộn từ trên xuống dưới (để các khối hiện-dần-theo-cuộn kịp hiện),
   rồi chụp full-page ở 3 kích thước, lưu vào `screenshots/vong-N/`:
   - Mobile 375x812
   - Tablet 768x1024
   - Desktop 1440x900
2. XEM KỸ từng ảnh. Đóng vai senior product designer khó tính, chấm điểm 1–10:
   - Phân cấp thị giác (mắt nhìn vào đâu trước? CTA có nổi không?)
   - Khoảng cách & căn lề (lưới có đều không, có ô trống/thẻ lệch không?)
   - Typography (cỡ chữ, độ đậm, line-height, độ dài dòng, chữ có bị cắt không)
   - Màu sắc & contrast (WCAG AA trên nền tối; màu neon có bị lạm dụng không?)
   - Responsive (tràn ngang, vỡ layout, chữ < 12px, nút < 44px trên mobile)
   - Độ "cao cấp" (chỗ nào trông giống template / AI chung chung?)
   - Hiệu ứng (có chạy mượt không, có che nội dung không, reduced-motion có tắt được không)
3. Liệt kê vấn đề theo mức Cao / Trung bình / Thấp. Nếu nhiều vấn đề cùng một gốc
   (token spacing, cỡ chữ, màu), sửa ở gốc thay vì vá từng component.
4. Sửa code cho mọi vấn đề Cao và Trung bình, giữ đúng quy ước trong `fe/AGENTS.md`
   (FE không tự cộng tiền, nội dung tiếng Việt, tôn trọng `prefers-reduced-motion`).
5. Kiểm tra thêm: hover state, focus ring khi bấm Tab, console trình duyệt có lỗi không.
6. Quay lại bước 1 cho vòng tiếp theo.

## Điều kiện dừng
- Mọi tiêu chí đạt ≥ 8/10, hoặc đã hết 3 vòng.

## Trước khi báo xong
Chạy trong `fe/`: `pnpm lint`, `pnpm exec tsc --noEmit`, `pnpm build` — tất cả phải qua.

## Báo cáo cuối
Bảng điểm trước/sau từng vòng, danh sách những gì đã sửa (kèm `file:dòng`),
và những điểm còn tồn đọng cần người dùng quyết định.
