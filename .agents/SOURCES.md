# Nguồn gốc Agent Skills mã nguồn mở (`.agents/skills/`)

Ngày tải về: **2026-11-23**. Các skill dưới đây là hướng dẫn quy trình dành cho AI coding agent trong lúc phát triển (**dev-time**), không phải mã nguồn sản phẩm chạy runtime hay dữ liệu kinh doanh của TechDesk.

> Để giữ repo gọn nhẹ và tránh phình context của Antigravity, khi tải từ upstream đã lược bỏ các thư mục `evals/`, file `.zip` và các file `AGENTS.md` tổng hợp dung lượng lớn (ví dụ file compiled 108 KB của `react-best-practices`).

| Thư mục skill trong repo | Kho nguồn GitHub | Đường dẫn gốc | Giấy phép | Ghi chú |
| :--- | :--- | :--- | :--- | :--- |
| `.agents/skills/ponytail/` | https://github.com/DietrichGebert/ponytail | `skills/ponytail` | MIT | Tư duy tối giản YAGNI, ưu tiên tính năng nền tảng thay vì viết thừa |
| `.agents/skills/karpathy-guidelines/` | https://github.com/multica-ai/andrej-karpathy-skills | `skills/karpathy-guidelines` | Public GitHub repo *(không kèm file LICENSE riêng)* | Đọc/hỏi rõ trước khi code, sửa gọn đúng điểm cần sửa |
| `.agents/skills/systematic-debugging/` | https://github.com/obra/superpowers | `skills/systematic-debugging` | MIT | Điều tra nguyên nhân gốc từ log/trace trước khi sửa bug |
| `.agents/skills/test-driven-development/` | https://github.com/obra/superpowers | `skills/test-driven-development` | MIT | Viết test thất bại trước khi code tính năng/sửa lỗi |
| `.agents/skills/verification-before-completion/` | https://github.com/obra/superpowers | `skills/verification-before-completion` | MIT | Bắt buộc chạy kiểm tra và đọc kết quả thực trước khi báo xong |
| `.agents/skills/receiving-code-review/` | https://github.com/obra/superpowers | `skills/receiving-code-review` | MIT | Tiếp thu và xác minh góp ý review PR có cơ sở kỹ thuật |
| `.agents/skills/frontend-design/` | https://github.com/anthropics/skills | `skills/frontend-design` | Apache-2.0 *(kèm `LICENSE.txt`)* | Thẩm mỹ giao diện có chủ đích, tránh UI rập khuôn |
| `.agents/skills/shadcn/` | https://github.com/shadcn-ui/ui | `skills/shadcn` | MIT | Quy chuẩn tạo/tùy biến component `shadcn/ui` *(đã bỏ `evals/`)* |
| `.agents/skills/vercel-react-best-practices/` | https://github.com/vercel-labs/agent-skills | `skills/react-best-practices` | MIT | Quy tắc hiệu năng React & Next.js *(đã bỏ `AGENTS.md` 108 KB)* |
| `.agents/skills/supabase-postgres-best-practices/` | https://github.com/supabase/agent-skills | `skills/supabase-postgres-best-practices` | MIT | Thiết kế query, index, lock và hiệu năng PostgreSQL |
