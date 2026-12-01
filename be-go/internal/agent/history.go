package agent

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"

	"github.com/cloudwego/eino/schema"

	"techdesk.local/be-go/internal/approvals"
	"techdesk.local/be-go/internal/business"
	"techdesk.local/be-go/internal/sessions"
	"techdesk.local/be-go/internal/store"
)

// Trí nhớ Agent của Go nằm trong chat_messages (không dùng checkpoint LangGraph, D15): lượt do Go
// trả lời lưu thêm trace.agent_messages (AI gọi tool, kết quả tool, nhắc kiểm duyệt, câu trả lời)
// và trace.tool_records. Lượt cũ của Python và lời nhắn chủ động được dựng lại thành AIMessage.

// StoredMessage là dạng JSON của một message trong trace.agent_messages.
type StoredMessage struct {
	Role       string            `json:"role"`
	Content    string            `json:"content"`
	ToolCalls  []schema.ToolCall `json:"tool_calls,omitempty"`
	ToolCallID string            `json:"tool_call_id,omitempty"`
	ToolName   string            `json:"tool_name,omitempty"`
}

// EncodeMessages chuyển message mới của lượt sang dạng lưu trữ.
func EncodeMessages(msgs []*schema.Message) []StoredMessage {
	out := make([]StoredMessage, 0, len(msgs))
	for _, m := range msgs {
		out = append(out, StoredMessage{Role: string(m.Role), Content: MessageText(m), ToolCalls: m.ToolCalls,
			ToolCallID: m.ToolCallID, ToolName: m.ToolName})
	}
	return out
}

func decodeMessages(v any) ([]*schema.Message, bool) {
	raw, err := json.Marshal(v)
	if err != nil {
		return nil, false
	}
	var stored []StoredMessage
	if json.Unmarshal(raw, &stored) != nil || len(stored) == 0 {
		return nil, false
	}
	out := make([]*schema.Message, 0, len(stored))
	for _, s := range stored {
		out = append(out, &schema.Message{Role: schema.RoleType(s.Role), Content: s.Content, ToolCalls: s.ToolCalls,
			ToolCallID: s.ToolCallID, ToolName: s.ToolName})
	}
	return out, true
}

func decodeRecords(v any) []Record {
	list, ok := v.([]any)
	if !ok {
		return nil
	}
	var out []Record
	for _, it := range list {
		m, ok := it.(map[string]any)
		if !ok {
			continue
		}
		out = append(out, Record{TurnID: business.PyStr(valueOr(m["turn_id"], "")), ToolCallID: business.PyStr(valueOr(m["tool_call_id"], "")),
			Name: business.PyStr(valueOr(m["name"], "")), OK: m["ok"] == true, Output: asObj(m["output"])})
	}
	return out
}

func asObj(v any) map[string]any {
	if m, ok := v.(map[string]any); ok {
		return m
	}
	return map[string]any{}
}

// HumanMessage dựng tin nhắn khách như chat.py (kèm thẻ ảnh và image_ref).
func HumanMessage(text, imageRef string) *schema.Message {
	if imageRef == "" {
		return schema.UserMessage(text)
	}
	return &schema.Message{Role: schema.User, Content: fmt.Sprintf("%s\n[ĐÍNH KÈM ẢNH: image_ref=%s]", text, imageRef),
		Extra: map[string]any{"image_ref": imageRef}}
}

// LoadState dựng lại messages + tool_records của phiên từ chat_messages.
func LoadState(ctx context.Context, db store.Querier, sessionID string) (*State, error) {
	rows, err := sessions.LoadMessages(ctx, db, sessionID)
	if err != nil {
		return nil, err
	}
	st := &State{}
	for _, m := range rows {
		switch m.Role {
		case "user":
			ref, _ := m.Trace["image_ref"].(string)
			text := m.Content
			if ref != "" && strings.HasSuffix(text, fmt.Sprintf("[ĐÍNH KÈM ẢNH: image_ref=%s]", ref)) {
				st.Messages = append(st.Messages, &schema.Message{Role: schema.User, Content: text, Extra: map[string]any{"image_ref": ref}})
			} else {
				st.Messages = append(st.Messages, HumanMessage(text, strings.TrimSpace(ref)))
			}
		case "assistant":
			if msgs, ok := decodeMessages(m.Trace["agent_messages"]); ok {
				st.Messages = append(st.Messages, msgs...)
				st.Records = append(st.Records, decodeRecords(m.Trace["tool_records"])...)
				continue
			}
			st.Messages = append(st.Messages, schema.AssistantMessage(m.Content, nil))
			if m.Trace["proactive"] == true {
				var arts []map[string]any
				for _, a := range listOfAny(m.Trace["artifacts"]) {
					if am, ok := a.(map[string]any); ok {
						arts = append(arts, am)
					}
				}
				turn := business.PyStr(valueOr(m.Trace["turn_id"], "proactive"))
				st.Records = append(st.Records, Record{TurnID: turn, ToolCallID: turn, Name: "proactive_approval_notice", OK: true,
					Output: asObj(normalizeAny(approvals.BuildGrounding(arts)))})
			}
		}
	}
	return st, nil
}

func normalizeAny(v any) any {
	raw, _ := json.Marshal(v)
	return store.DecodeAny(raw)
}
