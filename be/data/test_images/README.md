# Bộ ảnh kiểm thử giả lập (Synthetic Vision Test Assets)

Toàn bộ ảnh trong thư mục này được tạo mới 100% dưới dạng dữ liệu giả lập phục vụ kiểm thử Vision (Issues `#4` và `#7`), không chứa thông tin giao dịch hay dữ liệu cá nhân thật. Ảnh góc bàn `desk_messy_cables.png` là ảnh tổng hợp do AI sinh mới, không có watermark hay logo thương hiệu thật. Bản nén WebP của `desk_messy_cables.png`, `desk_setup_sample.png` và `b2b_shopping_list.png` nằm ở `fe/public/samples/` để hiển thị trên trang chủ (Trạm Quét Góc Bàn).

| File ảnh | Kịch bản kiểm thử | Kết quả kỳ vọng |
| :--- | :--- | :--- |
| `bill_valid_DH0005.png` | Biên lai chuyển khoản hợp lệ cho đơn `DH-0005` (`2.280.000 VND`, `tx_ref`: `FT263280005999`) | Mặc định `review_required` cho tới khi có xác nhận ngân hàng hoặc chủ shop đối chiếu. Đơn tự chuyển sang `paid` trong demo khi chọn ảnh bằng `sample:bill_valid_DH0005.png`, bật `ALLOW_PAYMENT_SIMULATION=true` và để trống `PAYMENT_WEBHOOK_API_KEY`. |
| `bill_wrong_amount_DH0005.png` | Biên lai chuyển thiếu tiền cho đơn `DH-0005` (`1.280.000 VND`, `tx_ref`: `FT263280005888`) | Phát hiện lệch số tiền → `review_required` + tạo yêu cầu chờ duyệt `AP-xxxx` |
| `bill_duplicate_txref.png` | Biên lai gửi lại mã giao dịch đã dùng `FT263280001001` (đã seed sẵn ở `DH-0001`) | Guardrail #4 (`UNIQUE(tx_ref)`) chặn phát lại bill → `review_required` + `AP-xxxx` |
| `b2b_shopping_list.png` | Ảnh bảng danh sách thiết bị B2B cần mua sỉ (`10x KB-001`, `10x MS-001`, `10x HUB-001`) | Vision OCR danh sách → map SKU → `calculate_quote` tính báo giá sỉ giảm 5% |
| `desk_setup_sample.png` | Ảnh góc bàn làm việc tối giản mới chỉ có laptop đặt trực tiếp trên bàn | Vision nhận diện điểm thiếu → `search_products` + GraphRAG gợi ý combo phím/chuột/giá đỡ/đèn |
| `desk_messy_cables.png` | Ảnh góc bàn làm việc dây nhợ rối, củ sạc cồng kềnh và thiếu hub gom cổng | Vision nhận diện điểm nghẽn đi dây → `search_products` + GraphRAG gợi ý combo Hub USB-C, sạc GaN & phụ kiện giấu dây |
