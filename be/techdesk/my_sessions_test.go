package techdesk

import "testing"

// Tiêu đề/tóm tắt phiên chat trên trang tài khoản bỏ thẻ ảnh nội bộ và cắt gọn (QA sheet TC-024).
func TestSessionPreview(t *testing.T) {
	if got := sessionPreview("Góc bàn mình rối quá\n[ĐÍNH KÈM ẢNH: image_ref=img_abc]", 80); got != "Góc bàn mình rối quá" {
		t.Fatalf("got %q", got)
	}
	if got := sessionPreview("[ĐÍNH KÈM ẢNH: image_ref=img_abc]", 80); got != "(Ảnh đính kèm)" {
		t.Fatalf("got %q", got)
	}
	if got := sessionPreview("Bàn phím cơ cho MacBook giá bao nhiêu vậy shop ơi", 20); got != "Bàn phím cơ cho MacB…" {
		t.Fatalf("got %q", got)
	}
}

func TestSessionPreviewStripsMarkdown(t *testing.T) {
	if got := sessionPreview("**Chuột MS-003** Giá bán: **490.000đ**\n- Tồn `30`", 80); got != "Chuột MS-003 Giá bán: 490.000đ - Tồn 30" {
		t.Fatalf("got %q", got)
	}
}
