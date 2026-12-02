package agent

import (
	"bytes"
	"context"
	"errors"
	"go/format"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/cloudwego/eino/components/model"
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

type failingCounterModel struct {
	calls int
	err   error
	reply string
}

func (m *failingCounterModel) WithTools([]*schema.ToolInfo) (model.ToolCallingChatModel, error) {
	return m, nil
}

func (m *failingCounterModel) Generate(_ context.Context, _ []*schema.Message, _ ...model.Option) (*schema.Message, error) {
	m.calls++
	if m.err != nil {
		return nil, m.err
	}
	return schema.AssistantMessage(m.reply, nil), nil
}

func (m *failingCounterModel) Stream(ctx context.Context, in []*schema.Message, opts ...model.Option) (*schema.StreamReader[*schema.Message], error) {
	msg, err := m.Generate(ctx, in, opts...)
	if err != nil {
		return nil, err
	}
	return schema.StreamReaderFromArray([]*schema.Message{msg}), nil
}

func TestGeminiDisablesThinkingByDefaultAndFallbackCircuitBreaker(t *testing.T) {
	cfg := LLMConfig{
		GLMAPIKey:    "glm-key",
		GLMBaseURL:   "https://example.invalid/v4",
		GLMModel:     "glm-5.3-flash",
		GoogleAPIKey: "gem-key",
		GeminiModel:  "gemini-2.5-flash",
		Timeout:      10 * time.Second,
		MaxRetries:   2,
	}

	textBound, err := cfg.TextModel().WithTools(ToolInfos())
	if err != nil {
		t.Fatalf("TextModel.WithTools: %v", err)
	}
	fb, ok := textBound.(*Fallback)
	if !ok || len(fb.Models) != 2 {
		t.Fatalf("expected 2-candidate Fallback, got %T (%d)", textBound, len(fb.Models))
	}
	primary := fb.Models[0].(*OpenAICompat)
	gemini := fb.Models[1].(*OpenAICompat)
	if primary.MaxRetries != 0 || gemini.MaxRetries != 2 {
		t.Fatalf("expected fast failover retries primary=0 secondary=2, got %d / %d", primary.MaxRetries, gemini.MaxRetries)
	}
	if gemini.ExtraBody["reasoning_effort"] != "none" || gemini.MaxTokens != 1200 {
		t.Fatalf("expected gemini thinking disabled and max_tokens=1200, got extra=%+v max_tokens=%d", gemini.ExtraBody, gemini.MaxTokens)
	}

	ocrRaw := cfg.ReceiptOCRModel()
	if ocrRaw == nil {
		t.Fatal("expected non-nil ReceiptOCRModel")
	}
	ocrFB := ocrRaw.(*Fallback)
	ocrGemini := ocrFB.Models[1].(*OpenAICompat)
	if ocrGemini.ExtraBody["reasoning_effort"] != "none" || ocrGemini.MaxTokens != 512 {
		t.Fatalf("expected OCR gemini thinking disabled and max_tokens=512, got extra=%+v max_tokens=%d", ocrGemini.ExtraBody, ocrGemini.MaxTokens)
	}

	broken := &failingCounterModel{err: errors.New("429")}
	healthy := &failingCounterModel{reply: "ok from backup"}
	cb := &Fallback{Models: []model.ToolCallingChatModel{broken, healthy}, Cooldown: time.Minute}
	for i := 0; i < 3; i++ {
		msg, err := cb.Generate(context.Background(), []*schema.Message{schema.UserMessage("hi")})
		if err != nil || msg.Content != "ok from backup" {
			t.Fatalf("call %d failed: msg=%+v err=%v", i, msg, err)
		}
	}
	if broken.calls != 1 || healthy.calls != 3 {
		t.Fatalf("expected broken called once during cooldown, got broken=%d healthy=%d", broken.calls, healthy.calls)
	}

	healthy.err = errors.New("backup down")
	if _, err := cb.Generate(context.Background(), []*schema.Message{schema.UserMessage("hi")}); err == nil || broken.calls != 2 {
		t.Fatalf("expected safety-net retry of cooled primary when all else fails, broken.calls=%d err=%v", broken.calls, err)
	}
}

func TestToolPromptStripsArtifactAndCompactsOldHistory(t *testing.T) {
	r, err := NewRunner(&Deps{}, &Mock{}, &Mock{}, "TechDesk", false)
	if err != nil {
		t.Fatalf("NewRunner: %v", err)
	}
	orig := Tools["search_products"]
	Tools["search_products"] = func(_ context.Context, _ *Deps, _ map[string]any, _ ToolConfig) map[string]any {
		return map[string]any{
			"ok": true,
			"items": []any{map[string]any{
				"sku": "KB-001", "name": "KeyFlow K2", "price": 1890000, "stock": 12,
				"description": strings.Repeat("Mô tả chi tiết ", 40),
				"specs":       map[string]any{"switch": "Brown"},
			}},
			"artifact": map[string]any{"type": "products", "items": []any{map[string]any{"sku": "KB-001", "image_url": "/img.png"}}},
		}
	}
	defer func() { Tools["search_products"] = orig }()

	r.DraftDiscounts, r.LiveOrders, r.Profile = nil, nil, nil
	res, err := r.RunTurn(context.Background(), &State{Messages: []*schema.Message{schema.UserMessage("tìm bàn phím")}}, Identity{SessionID: "s-slim"}, "t1", Events{})
	if err != nil {
		t.Fatalf("RunTurn: %v", err)
	}
	if res.NewRecs[0].Output["artifact"] == nil {
		t.Fatal("Record.Output must preserve artifact for SSE cards")
	}
	if strings.Contains(res.NewMsgs[1].Content, `"artifact"`) {
		t.Fatalf("LLM ToolMessage must strip artifact payload, got %s", res.NewMsgs[1].Content)
	}

	bulkyOld := res.NewMsgs[1].Content
	recentTool := &schema.Message{Role: schema.Tool, ToolCallID: "c-recent", ToolName: "search_products", Content: bulkyOld}
	oldCall := &schema.Message{Role: schema.Assistant, ToolCalls: []schema.ToolCall{{ID: "c-old", Function: schema.FunctionCall{Name: "search_products"}}}}
	oldTool := &schema.Message{Role: schema.Tool, ToolCallID: "c-old", ToolName: "search_products", Content: bulkyOld}
	recentCall := &schema.Message{Role: schema.Assistant, ToolCalls: []schema.ToolCall{{ID: "c-recent", Function: schema.FunctionCall{Name: "search_products"}}}}

	msgs := []*schema.Message{
		schema.UserMessage("lượt 1"),
		oldCall,
		oldTool,
		schema.AssistantMessage("ok 1", nil),
		schema.UserMessage("lượt 2"),
		recentCall,
		recentTool,
		schema.AssistantMessage("ok 2", nil),
		schema.UserMessage("lượt 3"),
		schema.AssistantMessage("ok 3", nil),
		schema.UserMessage("lượt 4"),
	}
	prepared, _ := r.preparePrompt(msgs)
	if !strings.Contains(oldTool.Content, `"description"`) {
		t.Fatal("preparePrompt must not mutate st.Messages in place")
	}
	if strings.Contains(prepared[2].Content, `"description"`) || !strings.Contains(prepared[2].Content, `"KB-001"`) {
		t.Fatalf("expected 3-turn-old tool message compacted keeping sku, got %s", prepared[2].Content)
	}
	if !strings.Contains(prepared[6].Content, `"description"`) {
		t.Fatalf("expected recent tool message kept intact, got %s", prepared[6].Content)
	}
}

func TestAgentGoFilesAreGofmtClean(t *testing.T) {
	for _, file := range []string{"llm.go", "orchestrator.go", "review_fixes_test.go"} {
		src, err := os.ReadFile(file)
		if err != nil {
			t.Fatalf("read %s: %v", file, err)
		}
		formatted, err := format.Source(src)
		if err != nil {
			t.Fatalf("format.Source(%s): %v", file, err)
		}
		if !bytes.Equal(src, formatted) {
			t.Fatalf("%s is not gofmt-formatted", file)
		}
	}
}
