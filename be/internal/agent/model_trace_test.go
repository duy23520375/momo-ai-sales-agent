package agent

import (
	"context"
	"errors"
	"testing"

	"github.com/cloudwego/eino/components/model"
	"github.com/cloudwego/eino/schema"
)

type namedFakeModel struct {
	name string
	err  error
}

func (m *namedFakeModel) ModelName() string { return m.name }
func (m *namedFakeModel) Generate(context.Context, []*schema.Message, ...model.Option) (*schema.Message, error) {
	if m.err != nil {
		return nil, m.err
	}
	return schema.AssistantMessage("ok từ "+m.name, nil), nil
}
func (m *namedFakeModel) Stream(context.Context, []*schema.Message, ...model.Option) (*schema.StreamReader[*schema.Message], error) {
	return nil, errors.New("không dùng")
}
func (m *namedFakeModel) WithTools([]*schema.ToolInfo) (model.ToolCallingChatModel, error) {
	return m, nil
}

// Trace phải ghi model thật sự trả lời, kể cả khi đã chuyển sang model dự phòng (QA sheet TC-074).
func TestFallbackTagsAnsweringModel(t *testing.T) {
	fb := &Fallback{Models: []model.ToolCallingChatModel{
		&namedFakeModel{name: "glm-5.3-flash", err: errors.New("401")},
		&namedFakeModel{name: "gemini-3.8-flash"},
	}}
	msg, err := fb.Generate(context.Background(), []*schema.Message{schema.UserMessage("hi")})
	if err != nil {
		t.Fatal(err)
	}
	if got := TurnModel([]*schema.Message{schema.UserMessage("hi"), msg}); got != "gemini-3.8-flash" {
		t.Fatalf("TurnModel = %q, want gemini-3.8-flash", got)
	}
	if got := TurnModel([]*schema.Message{schema.AssistantMessage("fallback", nil)}); got != "" {
		t.Fatalf("không có model thì trả rỗng, got %q", got)
	}
	if (&OpenAICompat{Model: "glm-5.3-flash"}).ModelName() != "glm-5.3-flash" {
		t.Fatal("OpenAICompat phải báo tên model")
	}
}
