package agent

import "testing"

// Khách báo sản phẩm đã mua bị lỗi: câu đầu bắt buộc là lời đồng cảm (QA sheet TC-062/TC-060).
func TestEnsureEmpathyOpening(t *testing.T) {
	complaint := "Bàn phím KB-001 mới mua tuần trước mà nay tự nhiên liệt phím Space, bực mình thật sự!"
	got := EnsureEmpathyOpening(complaint, "Dạ với lỗi liệt phím Space, anh/chị thử 2 bước đơn giản trước xem nhé.")
	want := EmpathyOpening + "Với lỗi liệt phím Space, anh/chị thử 2 bước đơn giản trước xem nhé."
	if got != want {
		t.Fatalf("got %q\nwant %q", got, want)
	}
	already := "Dạ em rất tiếc khi bàn phím của anh/chị gặp lỗi ạ. Anh/chị thử…"
	if EnsureEmpathyOpening(complaint, already) != already {
		t.Fatal("đã có lời đồng cảm thì giữ nguyên")
	}
	for _, presale := range []string{
		"Bàn phím KB-001 dùng lâu có hay bị lỗi không?",
		"Tư vấn giúp mình bàn phím gõ êm",
		"Bảo hành KB-001 mấy tháng?",
	} {
		reply := "Dạ KB-001 bảo hành 24 tháng ạ."
		if EnsureEmpathyOpening(presale, reply) != reply {
			t.Errorf("câu hỏi trước khi mua %q không được thêm lời xin lỗi", presale)
		}
	}
	missing := "Đơn sỉ DH-0002 bị thiếu mất 2 hub USB-C, xử lý gấp giúp mình!"
	if got := EnsureEmpathyOpening(missing, "Dạ em đã xác thực đơn DH-0002."); got != EmpathyOpening+"Em đã xác thực đơn DH-0002." {
		t.Errorf("giao thiếu hàng cũng phải đồng cảm trước, got %q", got)
	}
}
