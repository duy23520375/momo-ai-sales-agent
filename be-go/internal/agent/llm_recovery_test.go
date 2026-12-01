package agent

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"testing"

	"github.com/cloudwego/eino/components/model"
	"github.com/cloudwego/eino/schema"
)

func TestRecoverTextToolCallsPreservesStringsAndCoercesTypes(t *testing.T) {
	raw := "Để em lưu thông tin và tạo đơn ạ.\n" +
		"save_customer_profile<arg_key>phone</arg_key><arg_value>0839070805</arg_value>" +
		"<arg_key>budget</arg_key><arg_value>2500000</arg_value></tool_call>\n" +
		"<tool_call>create_order_with_qr<arg_key>items</arg_key><arg_value>[{\"sku\":\"KB-001\",\"qty\":2}]</arg_value>" +
		"<arg_key>confirmed_by_user</arg_key><arg_value>True</arg_value></tool_call>"

	seq := 0
	recovered := RecoverTextToolCalls(schema.AssistantMessage(raw, nil), func() string {
		seq++
		return fmt.Sprintf("rec-%d", seq)
	})
	if len(recovered.ToolCalls) != 2 {
		t.Fatalf("got %d tool calls, want 2", len(recovered.ToolCalls))
	}
	if recovered.ToolCalls[0].ID == recovered.ToolCalls[1].ID {
		t.Fatalf("expected distinct tool call IDs, got %q", recovered.ToolCalls[0].ID)
	}
	if strings.Contains(recovered.Content, "tool_call") || strings.Contains(recovered.Content, "arg_key") {
		t.Fatalf("markup leaked into content: %q", recovered.Content)
	}

	var saveArgs map[string]any
	if err := json.Unmarshal([]byte(recovered.ToolCalls[0].Function.Arguments), &saveArgs); err != nil {
		t.Fatalf("unmarshal save args: %v", err)
	}
	if saveArgs["phone"] != "0839070805" {
		t.Fatalf("expected leading-zero phone string preserved, got %#v", saveArgs["phone"])
	}
	if saveArgs["budget"] != float64(2500000) {
		t.Fatalf("expected numeric budget 2500000, got %#v", saveArgs["budget"])
	}

	var orderArgs map[string]any
	if err := json.Unmarshal([]byte(recovered.ToolCalls[1].Function.Arguments), &orderArgs); err != nil {
		t.Fatalf("unmarshal order args: %v", err)
	}
	if orderArgs["confirmed_by_user"] != true {
		t.Fatalf("expected boolean confirmed_by_user=true, got %#v", orderArgs["confirmed_by_user"])
	}
	items, ok := orderArgs["items"].([]any)
	if !ok || len(items) != 1 {
		t.Fatalf("expected parsed items array, got %#v", orderArgs["items"])
	}

	nullableRaw := "<tool_call>request_owner_approval\n" +
		"<arg_key>kind</arg_key><arg_value>b2b_discount</arg_value>\n" +
		"<arg_key>order_code</arg_key><arg_value>null</arg_value>\n" +
		"</tool_call>"
	nullableGot := RecoverTextToolCalls(schema.AssistantMessage(nullableRaw, nil), func() string { return "rec-null" })
	if len(nullableGot.ToolCalls) != 1 {
		t.Fatalf("expected 1 recovered call for nullable test, got %+v", nullableGot.ToolCalls)
	}
	var nullArgs map[string]any
	if err := json.Unmarshal([]byte(nullableGot.ToolCalls[0].Function.Arguments), &nullArgs); err != nil {
		t.Fatalf("unmarshal nullable args: %v", err)
	}
	if nullArgs["order_code"] != nil {
		t.Fatalf("expected nil for nullable string arg 'null', got %#v", nullArgs["order_code"])
	}
}

func TestRecoverTextToolCallsStripsUnknownToolAndPreservesWordsBeforeStrayTag(t *testing.T) {
	hallucinated := schema.AssistantMessage(
		"<tool_call>non_existent_tool<arg_key>x</arg_key><arg_value>1</arg_value></tool_call>",
		nil,
	)
	out := RecoverTextToolCalls(hallucinated, nil)
	if len(out.ToolCalls) != 0 {
		t.Fatalf("unexpected tool calls for unknown tool: %+v", out.ToolCalls)
	}
	if out.Content != recoveryFallbackText {
		t.Fatalf("expected fallback text, got %q", out.Content)
	}

	strayWord := schema.AssistantMessage("Dạ mẫu này còn hàng ok</tool_call>", nil)
	cleaned := RecoverTextToolCalls(strayWord, nil)
	if cleaned.Content != "Dạ mẫu này còn hàng ok" {
		t.Fatalf("expected ASCII word 'ok' preserved before stray tag, got %q", cleaned.Content)
	}
}

func TestToolCallExtraContentRoundTripAndOrphanToolGuard(t *testing.T) {
	extra := map[string]any{
		"extra_content": map[string]any{
			"google": map[string]any{"thought_signature": "sig-gemini3"},
		},
	}
	assistantWithCall := &schema.Message{
		Role: schema.Assistant,
		ToolCalls: []schema.ToolCall{{
			ID:       "call_1",
			Type:     "function",
			Function: schema.FunctionCall{Name: "search_products", Arguments: `{"query":"hub"}`},
			Extra:    extra,
		}},
	}
	pairedTool := &schema.Message{Role: schema.Tool, ToolCallID: "call_1", ToolName: "search_products", Content: `{"ok":true}`}
	orphanTool := &schema.Message{Role: schema.Tool, ToolCallID: "orphan_99", ToolName: "search_products", Content: `{"ok":true}`}

	encoded := EncodeMessages([]*schema.Message{assistantWithCall, pairedTool})
	raw, err := json.Marshal(encoded)
	if err != nil {
		t.Fatalf("marshal encoded: %v", err)
	}
	var asAny any
	_ = json.Unmarshal(raw, &asAny)
	decoded, ok := decodeMessages(asAny)
	if !ok || len(decoded) != 2 || decoded[0].Role != schema.Assistant || len(decoded[0].ToolCalls) != 1 {
		t.Fatalf("decodeMessages lost assistant tool_calls: ok=%v decoded=%+v", ok, decoded)
	}

	r := &Runner{Deps: &Deps{}}
	prepared, _ := r.preparePrompt([]*schema.Message{
		schema.UserMessage("lượt 1"),
		orphanTool,
		decoded[0],
		decoded[1],
		schema.AssistantMessage("Đã tìm thấy hub.", nil),
		schema.UserMessage("lượt 2"),
	})
	if len(prepared) != 5 {
		t.Fatalf("expected orphan tool message dropped (len=5), got len=%d", len(prepared))
	}
	oa := toOpenAI(prepared)
	if len(oa[1].ToolCalls) != 1 || oa[1].ToolCalls[0].ExtraContent["google"] == nil {
		t.Fatalf("expected Gemini extra_content preserved in toOpenAI, got %+v", oa[1].ToolCalls)
	}
}

func TestRunTurnNewMsgsKeepsInitialAssistantToolCall(t *testing.T) {
	r, err := NewRunner(&Deps{}, &Mock{}, &Mock{}, "TechDesk", false)
	if err != nil {
		t.Fatalf("NewRunner: %v", err)
	}
	// Thay search_products tạm trong test để không cần DB thật.
	orig := Tools["search_products"]
	Tools["search_products"] = func(_ context.Context, _ *Deps, _ map[string]any, _ ToolConfig) map[string]any {
		return map[string]any{"ok": true, "items": []any{map[string]any{"sku": "HUB-001", "name": "Hub 7in1"}}}
	}
	defer func() { Tools["search_products"] = orig }()

	st := &State{Messages: []*schema.Message{schema.UserMessage("hub usb-c")}}
	r.DraftDiscounts = nil
	r.LiveOrders = nil
	r.Profile = nil
	res, err := r.RunTurn(context.Background(), st, Identity{SessionID: "s1"}, "turn1", Events{})
	if err != nil {
		t.Fatalf("RunTurn: %v", err)
	}
	if len(res.NewMsgs) < 3 || res.NewMsgs[0].Role != schema.Assistant || len(res.NewMsgs[0].ToolCalls) == 0 {
		t.Fatalf("expected NewMsgs[0] to be Assistant with ToolCalls, got %+v", res.NewMsgs)
	}
	if res.NewMsgs[1].Role != schema.Tool {
		t.Fatalf("expected NewMsgs[1] to be Tool message, got %+v", res.NewMsgs[1])
	}
}

type cancelOnSecondCallModel struct {
	cancel context.CancelFunc
	calls  int
}

func (m *cancelOnSecondCallModel) WithTools([]*schema.ToolInfo) (model.ToolCallingChatModel, error) {
	return m, nil
}
func (m *cancelOnSecondCallModel) Generate(ctx context.Context, _ []*schema.Message, _ ...model.Option) (*schema.Message, error) {
	m.calls++
	if m.calls == 1 {
		return toolCallMsg("c1", "search_products", map[string]any{"query": "hub"}), nil
	}
	m.cancel()
	return nil, ctx.Err()
}
func (m *cancelOnSecondCallModel) Stream(ctx context.Context, in []*schema.Message, opts ...model.Option) (*schema.StreamReader[*schema.Message], error) {
	msg, err := m.Generate(ctx, in, opts...)
	if err != nil {
		return nil, err
	}
	return schema.StreamReaderFromArray([]*schema.Message{msg}), nil
}

func TestInterruptedTurnRecoveryAndGuardrailFallbackOverwrite(t *testing.T) {
	recs := []Record{{
		TurnID: "t1",
		Name:   "create_order_with_qr",
		OK:     true,
		Output: map[string]any{
			"order_code":     "DH-0088",
			"total":          int64(1890000),
			"payment_method": "vietqr",
			"payment_status": "pending",
			"vietqr_url":     "https://img.vietqr.io/image/970422-123456-compact2.png",
		},
	}}
	got := InterruptedTurnRecoveryText(recs)
	if !strings.Contains(got, "DH-0088") || !strings.Contains(got, "1.890.000") {
		t.Fatalf("expected CheckoutPaymentMessage recovery text, got %q", got)
	}

	// Khi ctx bị hủy ở bước LLM thứ 2 sau khi tool đã chạy, RunTurn vẫn phải trả NewRecs để lưu bền (#6).
	orig := Tools["search_products"]
	Tools["search_products"] = func(_ context.Context, _ *Deps, _ map[string]any, _ ToolConfig) map[string]any {
		return map[string]any{"ok": true, "items": []any{map[string]any{"sku": "HUB-001", "name": "Hub 7in1"}}}
	}
	defer func() { Tools["search_products"] = orig }()

	cctx, cancel := context.WithCancel(context.Background())
	cm := &cancelOnSecondCallModel{cancel: cancel}
	rc, err := NewRunner(&Deps{}, cm, cm, "TechDesk", false)
	if err != nil {
		t.Fatalf("NewRunner: %v", err)
	}
	rc.DraftDiscounts, rc.LiveOrders, rc.Profile = nil, nil, nil
	partial, err := rc.RunTurn(cctx, &State{Messages: []*schema.Message{schema.UserMessage("hub")}}, Identity{SessionID: "s-cancel"}, "turn-c", Events{})
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("expected context.Canceled, got %v", err)
	}
	if partial == nil || len(partial.NewRecs) != 1 || len(partial.NewMsgs) < 2 {
		t.Fatalf("expected partial NewRecs/NewMsgs preserved on cancel, got %+v", partial)
	}

	// Khi cả 2 vòng Guardrails đều fail, message vi phạm phải bị ghi đè bằng GuardrailFallbackText (#10).
	badModel := &alwaysViolateModel{}
	r, err := NewRunner(&Deps{}, badModel, badModel, "TechDesk", false)
	if err != nil {
		t.Fatalf("NewRunner: %v", err)
	}
	r.DraftDiscounts, r.LiveOrders, r.Profile = nil, nil, nil
	st := &State{Messages: []*schema.Message{schema.UserMessage("báo giá")}}
	res, err := r.RunTurn(context.Background(), st, Identity{SessionID: "s-guard"}, "turn-g", Events{})
	if err != nil {
		t.Fatalf("RunTurn: %v", err)
	}
	if res.Text != GuardrailFallbackText {
		t.Fatalf("expected GuardrailFallbackText, got %q", res.Text)
	}
	if len(res.NewMsgs) != 3 {
		t.Fatalf("expected exactly 3 NewMsgs [bad1, hint, fallbackOverwrite], got %d: %+v", len(res.NewMsgs), res.NewMsgs)
	}
	if res.NewMsgs[len(res.NewMsgs)-1].Content != GuardrailFallbackText {
		t.Fatalf("expected last NewMsg overwritten with fallback, got %q", res.NewMsgs[len(res.NewMsgs)-1].Content)
	}
}

type alwaysViolateModel struct{}

func (m *alwaysViolateModel) WithTools([]*schema.ToolInfo) (model.ToolCallingChatModel, error) {
	return m, nil
}
func (m *alwaysViolateModel) Generate(context.Context, []*schema.Message, ...model.Option) (*schema.Message, error) {
	return schema.AssistantMessage("Giá mẫu KB-999 là 9.999.000đ ạ.", nil), nil
}
func (m *alwaysViolateModel) Stream(ctx context.Context, in []*schema.Message, opts ...model.Option) (*schema.StreamReader[*schema.Message], error) {
	msg, err := m.Generate(ctx, in, opts...)
	if err != nil {
		return nil, err
	}
	return schema.StreamReaderFromArray([]*schema.Message{msg}), nil
}
