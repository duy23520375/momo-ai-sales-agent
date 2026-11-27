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
| `.agents/skills/emil-design-eng/` | https://github.com/emilkowalski/skills | `skills/emil-design-eng` @ `64eb3de` | MIT *(kèm `LICENSE`)* | Triết lý design-engineering: press/hover, easing tùy biến, clip-path, spring |
| `.agents/skills/animate/` | https://github.com/emilkowalski/skills | `skills/animate` @ `64eb3de` | MIT *(kèm `LICENSE`)* | Quy trình dựng một animation: có nên animate, công cụ, thuộc tính, easing, thời lượng |
| `.agents/skills/choreograph/` | https://github.com/emilkowalski/skills | `skills/choreograph` @ `64eb3de` | MIT *(kèm `LICENSE`)* | Điều phối nhiều phần tử cùng chuyển động: stagger, hero entrance, crossfade |
| `.agents/skills/animation-performance/` | https://github.com/emilkowalski/skills | `skills/animation-performance` @ `64eb3de` | MIT *(kèm `LICENSE`)* | Giữ animation trong frame budget, chỉ animate `transform`/`opacity` |
| `.agents/skills/web-design-guidelines/` | https://github.com/vercel-labs/agent-skills | `skills/web-design-guidelines` @ `5a37a63` | MIT *(kèm `LICENSE` của `web-interface-guidelines`)* | Checklist review UI: a11y, focus, form, animation, typography (đã bỏ `.zip`) |
| `.agents/skills/ui-ux-pro-max/` | https://github.com/nextlevelbuilder/ui-ux-pro-max-skill | `.claude/skills/ui-ux-pro-max` @ `0170613` | MIT *(kèm `LICENSE`)* | Kho dữ liệu thiết kế offline (style, bảng màu, font, 141 quy tắc UX) + script tra cứu *(đã tỉa gọn dữ liệu stack ngoài Next.js/React/Tailwind, `phosphor-icons-upstream.json`, `google-font*.{csv,json}` và `scripts/tests/`)* |
| `.agents/skills/gradient-border-flashlight/` | https://github.com/MengTo/Skills | `agent-skills/web-design/gradient-border-flashlight` @ `8b526e8` | MIT *(kèm `LICENSE`)* | Đèn pin theo con trỏ rọi sáng viền nhóm thẻ |
| `.agents/skills/css-border-gradient/` | https://github.com/MengTo/Skills | `agent-skills/web-design/css-border-gradient` @ `8b526e8` | MIT *(kèm `LICENSE`)* | Viền gradient cao cấp cho thẻ/panel (đã bỏ thư mục `demo/` chứa ảnh chụp web bên thứ ba) |
| `.agents/skills/framed-tech-dark-border-gradient/` | https://github.com/MengTo/Skills | `agent-skills/web-design/framed-tech-dark-border-gradient` @ `8b526e8` | MIT *(kèm `LICENSE`)* | Hệ thiết kế tối dạng khung kỹ thuật, viền gradient |
| `.agents/skills/ambient-section-particles/` | https://github.com/MengTo/Skills | `agent-skills/web-design/ambient-section-particles` @ `8b526e8` | MIT *(kèm `LICENSE`)* | Lớp hạt sáng trong section: canvas, tạm dừng khi khuất, reduced-motion |
| `.agents/skills/scroll-scrubbed-word-reveal/` | https://github.com/MengTo/Skills | `agent-skills/web-design/scroll-scrubbed-word-reveal` @ `8b526e8` | MIT *(kèm `LICENSE`)* | Chữ hiện dần theo tiến trình cuộn, giữ bản gốc cho trình đọc màn hình |
| `.agents/skills/marquee-loop/` | https://github.com/MengTo/Skills | `agent-skills/web-design/marquee-loop` @ `8b526e8` | MIT *(kèm `LICENSE`)* | Băng chạy vô tận liền mạch (đã bỏ `demo/` chứa ảnh bên thứ ba) |
| `.agents/skills/mesh-gradient-dark-blue-clean/` | https://github.com/MengTo/Skills | `agent-skills/web-design/mesh-gradient-dark-blue-clean` @ `8b526e8` | MIT *(kèm `LICENSE`)* | Nền mesh gradient tối, khung hero phát sáng (đã bỏ `demo/` chứa ảnh bên thứ ba) |
