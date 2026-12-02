package payments

import "testing"

// Theo hợp đồng API: biên lai mẫu tự chuyển paid khi bật ALLOW_PAYMENT_SIMULATION và để trống
// PAYMENT_WEBHOOK_API_KEY, kể cả LLM_MODE=live (QA sheet TC-048).
func TestOfflineDemoReceiptFollowsContract(t *testing.T) {
	ref := "sample:bill_valid_DH0005.png"
	live := ReceiptSettings{AllowPaymentSimulation: true, ShopAccountNo: "0123456831"}
	if !OfflineDemoReceipt(live, ref) {
		t.Fatal("live + simulation + webhook trống phải cho phép demo biên lai mẫu")
	}
	withKey := live
	withKey.PaymentWebhookAPIKey = "secret"
	if OfflineDemoReceipt(withKey, ref) {
		t.Fatal("đã cấu hình webhook thì phải chờ ngân hàng báo có")
	}
	off := live
	off.AllowPaymentSimulation = false
	if OfflineDemoReceipt(off, ref) || OfflineDemoReceipt(live, "img_abc123") {
		t.Fatal("tắt giả lập hoặc ảnh thật thì không được tự xác nhận")
	}
	ex := MockExtraction(ref, live.ShopAccountNo, "SHOP")
	if !live.validReceiver(ex.ReceiverAccount, ref) {
		t.Fatal("biên lai mẫu trong chế độ giả lập phải khớp tài khoản shop")
	}
	if !UseSampleExtraction(true, ref) || UseSampleExtraction(false, ref) || UseSampleExtraction(true, "img_abc123") {
		t.Fatal("chỉ dùng dữ liệu mẫu cố định cho ảnh sample:* khi bật giả lập")
	}
}
