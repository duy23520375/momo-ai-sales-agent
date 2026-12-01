package agent

import (
	"context"
	"strings"
	"testing"

	"github.com/cloudwego/eino/schema"

	"techdesk.local/be-go/internal/payments"
)

func TestReceiptPromptMatchesGenerated(t *testing.T) {
	if payments.ReceiptOCRSystemPrompt != ReceiptOCRSystemPrompt || payments.DemoOCRSyntheticNote != DemoOCRSyntheticNote {
		t.Fatal("prompt OCR trong payments lệch với bản sinh từ Python")
	}
}

func TestToolInfosCoverNineTools(t *testing.T) {
	infos := ToolInfos()
	if len(infos) != 9 {
		t.Fatalf("có %d tool", len(infos))
	}
	for _, info := range infos {
		js, err := info.ParamsOneOf.ToJSONSchema()
		if err != nil || js == nil || info.Desc == "" {
			t.Fatalf("%s: schema=%v err=%v", info.Name, js, err)
		}
		if _, ok := Tools[info.Name]; !ok {
			t.Fatalf("thiếu hàm cho %s", info.Name)
		}
	}
}

func TestRequestedProductSKU(t *testing.T) {
	cases := map[string]string{
		"KB-001": "KB-001", "ma san pham: kb001": "KB-001", "gia kb-001 bao nhieu": "KB-001",
		"so sanh kb-001 va kb-002": "", "mua kb-001": "", "tu van ban phim": "", "kb-001 va ms-002 gia": "",
	}
	for in, want := range cases {
		if got := RequestedProductSKU(in); got != want {
			t.Errorf("RequestedProductSKU(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestMockModelCallsSearchThenAnswers(t *testing.T) {
	m := &Mock{}
	ctx := context.Background()
	first, _ := m.Generate(ctx, []*schema.Message{schema.UserMessage("hub usb-c")})
	if len(first.ToolCalls) != 1 || first.ToolCalls[0].Function.Name != "search_products" {
		t.Fatalf("lượt đầu phải gọi search_products: %+v", first)
	}
	tool := &schema.Message{Role: schema.Tool, ToolName: "search_products",
		Content: `{"ok":true,"items":[{"sku":"HUB-001","name":"Hub 7in1"}]}`}
	reply, _ := m.Generate(ctx, []*schema.Message{schema.UserMessage("hub"), first, tool})
	if reply.Content != "[MOCK] Em tìm thấy: Hub 7in1 (HUB-001)" {
		t.Fatalf("reply = %q", reply.Content)
	}
	receipt, _ := m.Generate(ctx, []*schema.Message{HumanMessage("bill DH-5", "sample:bill_valid_DH0005.png")})
	if receipt.ToolCalls[0].Function.Name != "verify_payment_receipt" || !strings.Contains(receipt.ToolCalls[0].Function.Arguments, "DH-0005") {
		t.Fatalf("receipt = %+v", receipt.ToolCalls)
	}
}

func TestConfirmedQuoteRequiresDeliveredSummary(t *testing.T) {
	quoteCall := schema.ToolCall{ID: "q1", Function: schema.FunctionCall{Name: "calculate_quote"}}
	msgs := []*schema.Message{
		schema.UserMessage("báo giá"),
		{Role: schema.Assistant, ToolCalls: []schema.ToolCall{quoteCall}},
		{Role: schema.Tool, ToolCallID: "q1", ToolName: "calculate_quote", Content: "{}"},
		schema.AssistantMessage("Tổng 1.300.000₫, SĐT 0901234567, thanh toán chuyển khoản. Xác nhận nhé?", nil),
		schema.UserMessage("chốt"),
	}
	recs := []Record{{TurnID: "t1", ToolCallID: "q1", Name: "calculate_quote", OK: true, Output: map[string]any{
		"lines": []any{map[string]any{"sku": "CAM-002", "qty": int64(2)}}, "total": int64(1300000)}}}
	args := map[string]any{"items": []any{map[string]any{"sku": "CAM-002", "qty": int64(2)}}, "phone": "0901234567",
		"payment_method": "vietqr"}
	got := getConfirmedPriorQuote(msgs, recs, "t2", args)
	if got == nil || got.Total == nil || *got.Total != 1300000 {
		t.Fatalf("phải xác nhận được: %+v", got)
	}
	msgs[4] = schema.UserMessage("chốt?")
	if getConfirmedPriorQuote(msgs, recs, "t2", args) != nil {
		t.Fatal("câu hỏi không phải lời chốt")
	}
	msgs[4] = schema.UserMessage("chốt")
	args["phone"] = "0912345678"
	if getConfirmedPriorQuote(msgs, recs, "t2", args) != nil {
		t.Fatal("SĐT không có trong bản tóm tắt phải bị chặn")
	}
}
