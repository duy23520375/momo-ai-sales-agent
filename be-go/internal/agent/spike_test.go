package agent

import (
	"context"
	"errors"
	"strings"
	"testing"

	"github.com/cloudwego/eino/schema"
)

func TestSpikeAgentEmitsToolEventsAndFinalReply(t *testing.T) {
	ctx := context.Background()
	var events []ToolEvent
	gate := NewToolGate(MaxToolCallsPerTurn, func(e ToolEvent) { events = append(events, e) })
	m := &ScriptedModel{ToolName: "search_products", ToolArgs: `{"query":"bàn phím"}`, Reply: "Dạ em gợi ý KB-001 ạ."}

	ag, err := NewSpikeAgent(ctx, m, gate)
	if err != nil {
		t.Fatalf("new agent: %v", err)
	}
	out, err := ag.Generate(ctx, []*schema.Message{schema.UserMessage("tư vấn bàn phím")})
	if err != nil {
		t.Fatalf("generate: %v", err)
	}
	if out.Content != "Dạ em gợi ý KB-001 ạ." {
		t.Fatalf("reply = %q", out.Content)
	}
	if len(events) != 2 || events[0].Phase != "start" || events[1].Phase != "end" {
		t.Fatalf("events = %+v", events)
	}
	if events[0].Name != "search_products" || !strings.Contains(events[0].Arguments, "bàn phím") {
		t.Fatalf("start event = %+v", events[0])
	}
	if !events[1].OK || events[1].Summary != "Tìm thấy 1 kết quả" {
		t.Fatalf("end event = %+v", events[1])
	}
	if gate.Calls() != 1 {
		t.Fatalf("calls = %d", gate.Calls())
	}
}

func TestToolGateBlocksSeventhCallInOneBatchBeforeExecution(t *testing.T) {
	ctx := context.Background()
	starts := 0
	gate := NewToolGate(MaxToolCallsPerTurn, func(e ToolEvent) {
		if e.Phase == "start" {
			starts++
		}
	})
	m := &ScriptedModel{ToolName: "search_products", ToolArgs: `{"query":"hub"}`, ToolCalls: 7, Reply: "x"}
	ag, err := NewSpikeAgent(ctx, m, gate)
	if err != nil {
		t.Fatalf("new agent: %v", err)
	}
	_, err = ag.Generate(ctx, []*schema.Message{schema.UserMessage("hub")})
	if !errors.Is(err, ErrToolBudgetExceeded) {
		t.Fatalf("err = %v, want ErrToolBudgetExceeded", err)
	}
	if gate.Calls() != MaxToolCallsPerTurn || starts != MaxToolCallsPerTurn {
		t.Fatalf("calls=%d starts=%d, want %d", gate.Calls(), starts, MaxToolCallsPerTurn)
	}
}
