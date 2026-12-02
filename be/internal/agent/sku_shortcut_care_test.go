package agent

import "testing"

// Tin báo lỗi/lập phiếu bảo hành có nhắc mã SKU không được rơi vào lối tắt tra cứu SKU (QA sheet TC-065).
func TestRequestedProductSKUSkipsWarrantyRequests(t *testing.T) {
	cases := map[string]string{
		FoldText("Đơn DH-0003 SĐT 0903000333: đèn LMP-001 bị chập chờn công tắc cảm ứng, lập phiếu bảo hành giúp mình"): "",
		FoldText("LMP-001 bị chập chờn, tạo phiếu bảo hành giúp mình"):                                                  "",
		FoldText("Đơn DH-0001 có KB-001 xem giúp mình"):                                                                 "",
		FoldText("Bảo hành KB-001 bao lâu?"):                                                                            "KB-001",
		FoldText("Xem thông tin LMP-001"):                                                                               "LMP-001",
	}
	for in, want := range cases {
		if got := RequestedProductSKU(in); got != want {
			t.Errorf("RequestedProductSKU(%q) = %q, want %q", in, got, want)
		}
	}
}

// "màu hồng"/"lợi ích" không phải báo lỗi: vẫn được trả lời nhanh qua lối tắt SKU.
func TestRequestedProductSKUKeepsLookupForNonDefectWords(t *testing.T) {
	for in, want := range map[string]string{
		FoldText("Giá KB-001 bản màu hồng bao nhiêu?"): "KB-001",
		FoldText("Xem chi tiết lợi ích của KB-001"):    "KB-001",
		FoldText("KB-001 bị hỏng phím"):                "",
	} {
		if got := RequestedProductSKU(in); got != want {
			t.Errorf("RequestedProductSKU(%q) = %q, want %q", in, got, want)
		}
	}
}
