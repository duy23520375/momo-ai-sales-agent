package agent

import (
	"context"
	"strings"
	"testing"
	"time"

	"github.com/cloudwego/eino/schema"

	"techdesk.local/be/internal/payments"
	"techdesk.local/be/internal/pyre"
	"techdesk.local/be/internal/retrieval"
)

func checkoutFixture(summary string) ([]*schema.Message, []Record) {
	quoteCall := schema.ToolCall{ID: "q1", Function: schema.FunctionCall{Name: "calculate_quote"}}
	msgs := []*schema.Message{
		schema.UserMessage("báo giá"),
		{Role: schema.Assistant, ToolCalls: []schema.ToolCall{quoteCall}},
		{Role: schema.Tool, ToolCallID: "q1", ToolName: "calculate_quote", Content: "{}"},
		schema.AssistantMessage(summary, nil),
		schema.UserMessage("chốt"),
	}
	recs := []Record{{TurnID: "t1", ToolCallID: "q1", Name: "calculate_quote", OK: true, Output: map[string]any{
		"lines": []any{map[string]any{"sku": "CAM-002", "qty": int64(2)}}, "total": int64(1300000)}}}
	return msgs, recs
}

// Mục 4: regex quá giờ trong bước kiểm bản tóm tắt phải chặn chốt đơn (fail-closed), kể cả ở
// nhánh coi "không khớp" là hợp lệ (tóm tắt không nhắc COD khi khách không ghi phương thức).
func TestConfirmedQuoteFailsClosedOnRegexTimeout(t *testing.T) {
	summary := "Tổng 1.300.000₫, SĐT 0901234567. " + strings.Repeat("a", 40) + "! Xác nhận nhé"
	msgs, recs := checkoutFixture(summary)
	args := map[string]any{"items": []any{map[string]any{"sku": "CAM-002", "qty": int64(2)}}, "phone": "0901234567"}
	if getConfirmedPriorQuote(msgs, recs, "t2", args) == nil {
		t.Fatal("trước khi giả lập timeout, tóm tắt hợp lệ phải xác nhận được")
	}
	saved := negQR
	negQR = pyre.MustCompileWithTimeout(`(a+)+$`, false, time.Microsecond)
	defer func() { negQR = saved }()
	if got := getConfirmedPriorQuote(msgs, recs, "t2", args); got != nil {
		t.Fatalf("regex quá giờ phải chặn chốt đơn, got %+v", got)
	}
}

func TestStripCurrencyAmountsRecordsTimeout(t *testing.T) {
	var tr pyre.Tracker
	if got := stripCurrencyAmounts("Giao 12 Lê Lợi, tổng 1.300.000₫", &tr); strings.Contains(got, "1.300.000") || tr.Err() != nil {
		t.Fatalf("got %q err %v", got, tr.Err())
	}
	if !summaryMatchesAddress("Giao 12 Lê Lợi, tổng 1.300.000₫", "12 Lê Lợi", &tr) {
		t.Fatal("địa chỉ khớp phải trả true khi không timeout")
	}
}

// Mục 2: nhận biết lượt đã tạo đơn để phát ngay xác nhận đơn thay vì báo lỗi.
func TestTurnCreatedOrder(t *testing.T) {
	order := Record{Name: "create_order_with_qr", OK: true, Output: map[string]any{"order_code": "DH-0077",
		"total": int64(1300000), "payment_method": "cod", "payment_status": "pending"}}
	if !TurnCreatedOrder([]Record{{Name: "calculate_quote", OK: true}, order}) {
		t.Fatal("phải nhận ra đơn đã tạo")
	}
	if TurnCreatedOrder([]Record{{Name: "create_order_with_qr", OK: false, Output: map[string]any{"error": "CONFIRMATION_REQUIRED"}}}) {
		t.Fatal("đơn lỗi không tính là đã tạo")
	}
	if text := InterruptedTurnRecoveryText([]Record{order}); !strings.Contains(text, "DH-0077") || !strings.Contains(text, "1.300.000") {
		t.Fatalf("text = %q", text)
	}
}

// OCR biên lai được phép chạy hết VISION_TIMEOUT_SECONDS, không bị cắt ở 15 giây của tool ghi.
func TestReceiptToolGetsVisionTimeout(t *testing.T) {
	r := &Runner{VisionTimeout: 28 * time.Second}
	if got := r.toolTimeout("verify_payment_receipt"); got != mutatingToolLimit+28*time.Second {
		t.Fatalf("receipt timeout = %v", got)
	}
	if got := r.toolTimeout("create_order_with_qr"); got != mutatingToolLimit {
		t.Fatalf("order timeout = %v", got)
	}
	if got := (&Runner{}).toolTimeout("verify_payment_receipt"); got != mutatingToolLimit {
		t.Fatalf("thiếu VisionTimeout phải giữ mặc định, got %v", got)
	}
}

func TestFraudDemoSampleReceiptsAllowedSafelyOnLive(t *testing.T) {
	if !payments.IsFraudDemoSampleReceipt("sample:bill_duplicate_txref.png") {
		t.Fatal("sample:bill_duplicate_txref.png phải là mẫu demo chống gian lận hợp lệ trên prod")
	}
	if !payments.IsFraudDemoSampleReceipt("sample:bill_wrong_amount_DH0005.png") {
		t.Fatal("sample:bill_wrong_amount_DH0005.png phải là mẫu demo chống gian lận hợp lệ trên prod")
	}
	if payments.IsFraudDemoSampleReceipt("sample:bill_valid_DH0005.png") {
		t.Fatal("sample:bill_valid_DH0005.png không được phép bỏ qua cổng mô phỏng trên prod")
	}
	deps := &Deps{LiveMode: true, AllowSim: false}
	out := toolVerifyPaymentReceipt(context.Background(), deps, map[string]any{
		"order_code": "DH-0005",
		"image_ref":  "sample:bill_valid_DH0005.png",
	}, ToolConfig{})
	if out["ok"] != false || out["error"] != "SAMPLE_RECEIPT_DISABLED" {
		t.Fatalf("expected SAMPLE_RECEIPT_DISABLED for valid bill in live mode, got %+v", out)
	}
}

func TestFinalizeTurnArtifactsMergesAndPrunesProducts(t *testing.T) {
	art1 := map[string]any{
		"type": "products",
		"items": []any{
			map[string]any{"sku": "KB-001", "name": "KeyFlow K2", "related": []retrieval.RelatedProduct{{SKU: "WR-001", Name: "Kê tay gỗ", Rel: "ACCESSORY_OF"}}},
			map[string]any{"sku": "KB-004", "name": "KeyFlow Air"},
			map[string]any{"sku": "LMP-003", "name": "Đèn bàn nhiễu"},
		},
	}
	art2 := map[string]any{
		"type": "products",
		"items": []any{
			map[string]any{"sku": "WR-001", "name": "Kê tay gỗ"},
			map[string]any{"sku": "KB-001", "name": "KeyFlow K2 duplicate"},
			map[string]any{"sku": "PAD-001", "name": "Lót bàn nhiễu"},
		},
	}
	quote := map[string]any{"type": "quote", "total": int64(2280000)}

	out := FinalizeTurnArtifacts([]map[string]any{art1, art2, quote}, "Gợi ý KB-001, KB-004 và WR-001 cho MacBook.")
	if len(out) != 2 || out[0]["type"] != "products" || out[1]["type"] != "quote" {
		t.Fatalf("unexpected artifact structure: %+v", out)
	}
	items := out[0]["items"].([]any)
	if len(items) != 3 {
		t.Fatalf("expected 3 pruned items, got %d: %+v", len(items), items)
	}
	for _, raw := range items {
		sku := raw.(map[string]any)["sku"]
		if sku == "LMP-003" || sku == "PAD-001" {
			t.Fatalf("unmentioned noisy SKU %v should have been pruned", sku)
		}
	}

	// Khi không nhắc mã SKU cụ thể trong văn bản, giới hạn tối đa 4 thẻ.
	var many []any
	for _, s := range []string{"KB-001", "KB-002", "KB-003", "KB-004", "KB-005"} {
		many = append(many, map[string]any{"sku": s, "name": s})
	}
	capped := FinalizeTurnArtifacts([]map[string]any{{"type": "products", "items": many}}, "Anh/chị xem các mẫu dưới đây nhé.")
	if got := len(capped[0]["items"].([]any)); got != 4 {
		t.Fatalf("expected fallback cap of 4 items, got %d", got)
	}
}
