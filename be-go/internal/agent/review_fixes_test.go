package agent

import (
	"strings"
	"testing"
	"time"

	"github.com/cloudwego/eino/schema"

	"techdesk.local/be-go/internal/pyre"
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
