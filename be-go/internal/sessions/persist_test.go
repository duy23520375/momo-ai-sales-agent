package sessions

import (
	"context"
	"fmt"
	"os"
	"strings"
	"testing"
	"time"

	"techdesk.local/be-go/internal/store"
)

func TestBuildAssistantTraceAndSimpleProtocolPersist(t *testing.T) {
	turn := Turn{
		SessionID:     fmt.Sprintf("test-sp-%d", time.Now().UnixNano()),
		TurnID:        "turn-sp-1",
		UserText:      "xin chào",
		AssistantText: "Dạ chào anh/chị",
		LatencyMS:     42,
		ToolCalls:     []map[string]any{{"name": "search_products", "ok": true, "summary": "1 kết quả"}},
		Guardrail:     map[string]any{"passed": true, "violations": []string{}, "retried": false},
		Extra:         map[string]any{"tool_records": []any{}},
	}
	tr := BuildAssistantTrace(turn)
	if tr["turn_id"] != "turn-sp-1" || tr["latency_ms"] != int64(42) {
		t.Fatalf("unexpected trace: %+v", tr)
	}

	rawDSN := strings.TrimSpace(os.Getenv("DATABASE_URL"))
	if rawDSN == "" {
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	st, err := store.NewSimpleProtocol(ctx, rawDSN)
	if err != nil {
		t.Fatalf("NewSimpleProtocol: %v", err)
	}
	defer st.Close()
	if st.Ping(ctx) != nil {
		return
	}
	defer func() {
		_, _ = st.Pool().Exec(context.Background(), "DELETE FROM chat_messages WHERE session_id = $1", turn.SessionID)
		_, _ = st.Pool().Exec(context.Background(), "DELETE FROM chat_sessions WHERE id = $1", turn.SessionID)
	}()

	if err := PersistTurn(ctx, st.Pool(), turn); err != nil {
		t.Fatalf("PersistTurn under SimpleProtocol failed: %v", err)
	}
}
