package agent

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"sync"

	"github.com/cloudwego/eino/components/model"
	"github.com/cloudwego/eino/components/tool"
	"github.com/cloudwego/eino/compose"
	"github.com/cloudwego/eino/flow/agent/react"
	"github.com/cloudwego/eino/schema"
)

// ErrToolBudgetExceeded được trả khi một lượt vượt MaxToolCallsPerTurn; tool KHÔNG được thực thi.
var ErrToolBudgetExceeded = errors.New("tool budget exceeded")

// ToolEvent là sự kiện tool quan sát được từ middleware Eino (nguồn cho frame SSE tool_start/tool_end).
type ToolEvent struct {
	Phase     string // "start" | "end"
	Name      string
	Arguments string
	OK        bool
	Summary   string
}

// ToolGate đếm và chặn tool call TRƯỚC khi tool chạy (§08: MaxStep của Eino đếm bước graph, không
// đếm từng call, nên ngưỡng 6 call/lượt phải tự đếm ở middleware).
type ToolGate struct {
	mu       sync.Mutex
	calls    int
	maxCalls int
	emit     func(ToolEvent)
}

func NewToolGate(maxCalls int, emit func(ToolEvent)) *ToolGate {
	if maxCalls <= 0 {
		maxCalls = MaxToolCallsPerTurn
	}
	if emit == nil {
		emit = func(ToolEvent) {}
	}
	return &ToolGate{maxCalls: maxCalls, emit: emit}
}

// Calls trả số tool call đã được cho chạy trong lượt.
func (g *ToolGate) Calls() int {
	g.mu.Lock()
	defer g.mu.Unlock()
	return g.calls
}

// Middleware bọc mọi InvokableTool: kiểm ngân sách → phát start → chạy → phát end.
func (g *ToolGate) Middleware() compose.ToolMiddleware {
	return compose.ToolMiddleware{
		Invokable: func(next compose.InvokableToolEndpoint) compose.InvokableToolEndpoint {
			return func(ctx context.Context, in *compose.ToolInput) (*compose.ToolOutput, error) {
				g.mu.Lock()
				if g.calls >= g.maxCalls {
					g.mu.Unlock()
					return nil, fmt.Errorf("%w: %s", ErrToolBudgetExceeded, in.Name)
				}
				g.calls++
				g.mu.Unlock()

				g.emit(ToolEvent{Phase: "start", Name: in.Name, Arguments: in.Arguments})
				out, err := next(ctx, in)
				ev := ToolEvent{Phase: "end", Name: in.Name, OK: err == nil}
				if err == nil && out != nil {
					ev.OK, ev.Summary = summarizeToolResult(out.Result)
				}
				g.emit(ev)
				return out, err
			}
		},
	}
}

func summarizeToolResult(raw string) (bool, string) {
	var payload struct {
		OK      bool   `json:"ok"`
		Summary string `json:"summary"`
	}
	if json.Unmarshal([]byte(raw), &payload) != nil {
		return false, ""
	}
	return payload.OK, payload.Summary
}

// fixedSearchTool là tool đọc trả kết quả cố định cho spike (không đụng DB).
type fixedSearchTool struct{}

func (fixedSearchTool) Info(context.Context) (*schema.ToolInfo, error) {
	return &schema.ToolInfo{
		Name: "search_products",
		Desc: "Tra cứu sản phẩm (spike: trả kết quả cố định).",
		ParamsOneOf: schema.NewParamsOneOfByParams(map[string]*schema.ParameterInfo{
			"query": {Type: schema.String, Desc: "Từ khóa tìm kiếm", Required: true},
		}),
	}, nil
}

func (fixedSearchTool) InvokableRun(_ context.Context, args string, _ ...tool.Option) (string, error) {
	var in struct {
		Query string `json:"query"`
	}
	if err := json.Unmarshal([]byte(args), &in); err != nil {
		return "", fmt.Errorf("invalid arguments: %w", err)
	}
	out, _ := json.Marshal(map[string]any{
		"ok":      true,
		"summary": "Tìm thấy 1 kết quả",
		"items":   []map[string]any{{"sku": "KB-001", "name": "Bàn phím cơ không dây KeyFlow K2 Pro (Mac/Win)", "price": 1890000}},
		"query":   in.Query,
	})
	return string(out), nil
}

// ScriptedModel là model giả tất định: chưa có kết quả tool → gọi tool `toolCalls` lần trong một
// message; đã có kết quả tool → trả lời văn bản. Dùng cho LLM_MODE=mock và test.
type ScriptedModel struct {
	ToolName  string
	ToolArgs  string
	ToolCalls int
	Reply     string
}

func (m *ScriptedModel) Generate(_ context.Context, input []*schema.Message, _ ...model.Option) (*schema.Message, error) {
	for _, msg := range input {
		if msg.Role == schema.Tool {
			return schema.AssistantMessage(m.Reply, nil), nil
		}
	}
	n := m.ToolCalls
	if n <= 0 {
		n = 1
	}
	calls := make([]schema.ToolCall, 0, n)
	for i := 0; i < n; i++ {
		calls = append(calls, schema.ToolCall{
			ID:       fmt.Sprintf("call-%d", i+1),
			Type:     "function",
			Function: schema.FunctionCall{Name: m.ToolName, Arguments: m.ToolArgs},
		})
	}
	return schema.AssistantMessage("", calls), nil
}

func (m *ScriptedModel) Stream(ctx context.Context, input []*schema.Message, opts ...model.Option) (*schema.StreamReader[*schema.Message], error) {
	msg, err := m.Generate(ctx, input, opts...)
	if err != nil {
		return nil, err
	}
	return schema.StreamReaderFromArray([]*schema.Message{msg}), nil
}

func (m *ScriptedModel) WithTools([]*schema.ToolInfo) (model.ToolCallingChatModel, error) {
	return m, nil
}

// NewSpikeAgent dựng ReAct agent duy nhất cho spike: tool chạy tuần tự, mọi call qua ToolGate.
func NewSpikeAgent(ctx context.Context, m model.ToolCallingChatModel, gate *ToolGate) (*react.Agent, error) {
	return react.NewAgent(ctx, &react.AgentConfig{
		ToolCallingModel: m,
		ToolsConfig: compose.ToolsNodeConfig{
			Tools:               []tool.BaseTool{fixedSearchTool{}},
			ExecuteSequentially: true,
			ToolCallMiddlewares: []compose.ToolMiddleware{gate.Middleware()},
		},
		MaxStep: 12,
	})
}
