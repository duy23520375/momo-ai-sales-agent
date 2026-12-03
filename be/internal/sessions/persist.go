package sessions

import (
	"context"
	"encoding/json"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"

	"techdesk.local/be/internal/store"
)

// Turn là một lượt hội thoại hoàn chỉnh cần lưu.
type Turn struct {
	SessionID, TurnID, UserText, AssistantText, UserImageRef string
	LatencyMS                                                int64
	ToolCalls                                                []map[string]any
	Guardrail                                                map[string]any
	Artifacts                                                []any
	CustomerID                                               *int64
	// Extra là các khóa trace bổ sung của Go (agent_messages, tool_records); Python bỏ qua.
	Extra map[string]any
	// Slots là thông tin khách tự cung cấp trong lượt (tên, SĐT, thiết bị, ngân sách, công ty, MST...) để gộp vào chat_sessions.slots.
	Slots map[string]any
}

// BuildAssistantTrace port build_assistant_trace.
func BuildAssistantTrace(t Turn) map[string]any {
	tools := make([]any, 0, len(t.ToolCalls))
	calls := make([]any, 0, len(t.ToolCalls))
	for _, tc := range t.ToolCalls {
		status := "done"
		if ok, has := tc["ok"]; has && ok != true {
			status = "error"
		}
		tools = append(tools, map[string]any{"name": tc["name"], "status": status, "summary": tc["summary"]})
		calls = append(calls, tc)
	}
	latency := t.LatencyMS
	if latency < 0 {
		latency = 0
	}
	var guard any
	if t.Guardrail != nil {
		guard = t.Guardrail
	}
	arts := t.Artifacts
	if arts == nil {
		arts = []any{}
	}
	trace := map[string]any{"turn_id": t.TurnID, "latency_ms": latency, "tool_calls": calls, "tools": tools,
		"guardrail": guard, "artifacts": arts}
	for k, v := range t.Extra {
		trace[k] = v
	}
	return trace
}

// PersistTurn port persist_chat_turn_in_session: upsert chat_sessions rồi lưu cặp user/assistant.
func PersistTurn(ctx context.Context, pool store.TxStarter, t Turn) error {
	trace, _ := json.Marshal(BuildAssistantTrace(t))
	return pgx.BeginFunc(ctx, pool, func(tx pgx.Tx) error {
		var validCustomer *int64
		if t.CustomerID != nil {
			var id int64
			err := tx.QueryRow(ctx, "SELECT id FROM customers WHERE id = $1", *t.CustomerID).Scan(&id)
			if err == nil {
				validCustomer = &id
			} else if !errors.Is(err, pgx.ErrNoRows) {
				return err
			}
		}
		cs, err := GetSession(ctx, tx, t.SessionID)
		if err != nil {
			return err
		}
		slotsJSON := []byte("{}")
		if len(t.Slots) > 0 {
			if b, err := json.Marshal(t.Slots); err == nil {
				slotsJSON = b
			}
		}
		if cs == nil {
			if _, err := tx.Exec(ctx, `INSERT INTO chat_sessions (id, customer_id, stage, cart, slots)
				VALUES ($1, $2, 'consult', '[]'::jsonb, $3::jsonb)`, t.SessionID, validCustomer, string(slotsJSON)); err != nil {
				return err
			}
		} else {
			owner := cs.CustomerID
			if validCustomer != nil {
				if owner == nil {
					owner = validCustomer
				} else if *owner != *validCustomer {
					var pwd *string
					err := tx.QueryRow(ctx, "SELECT password_hash FROM customers WHERE id = $1", *owner).Scan(&pwd)
					if err != nil && !errors.Is(err, pgx.ErrNoRows) {
						return err
					}
					if pwd == nil || *pwd == "" {
						owner = validCustomer
					}
				}
			}
			if _, err := tx.Exec(ctx, "UPDATE chat_sessions SET customer_id = $2, updated_at = $3, slots = coalesce(slots, '{}'::jsonb) || $4::jsonb WHERE id = $1",
				t.SessionID, owner, time.Now(), string(slotsJSON)); err != nil {
				return err
			}
		}
		userTrace := map[string]any{"turn_id": t.TurnID}
		if t.UserImageRef != "" {
			userTrace["image_ref"] = t.UserImageRef
		}
		ut, _ := json.Marshal(userTrace)
		if _, err := tx.Exec(ctx, "INSERT INTO chat_messages (session_id, role, content, trace) VALUES ($1, 'user', $2, $3::jsonb)",
			t.SessionID, t.UserText, string(ut)); err != nil {
			return err
		}
		_, err = tx.Exec(ctx, "INSERT INTO chat_messages (session_id, role, content, trace) VALUES ($1, 'assistant', $2, $3::jsonb)",
			t.SessionID, t.AssistantText, string(trace))
		return err
	})
}

// SessionOwner port get_session_account_owner: (customer_id, có mật khẩu).
func SessionOwner(ctx context.Context, db store.Querier, sessionID string) (*int64, bool, error) {
	var owner *int64
	var pwd *string
	err := db.QueryRow(ctx, `SELECT s.customer_id, c.password_hash FROM chat_sessions s
		LEFT JOIN customers c ON s.customer_id = c.id WHERE s.id = $1 LIMIT 1`, sessionID).Scan(&owner, &pwd)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, false, nil
	}
	if err != nil {
		return nil, false, err
	}
	return owner, pwd != nil && *pwd != "", nil
}
