package migrate

import (
	"context"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5/pgconn"
)

type spyQuerier struct{ ran []string }

func (s *spyQuerier) Exec(_ context.Context, sql string, _ ...any) (pgconn.CommandTag, error) {
	s.ran = append(s.ran, sql)
	return pgconn.CommandTag{}, nil
}

func TestEnsureSchemaCoversAllTablesAndIndexes(t *testing.T) {
	spy := &spyQuerier{}
	if err := EnsureSchema(context.Background(), spy); err != nil {
		t.Fatalf("EnsureSchema failed: %v", err)
	}
	joined := strings.Join(spy.ran, "\n")
	for _, want := range []string{
		"CREATE EXTENSION IF NOT EXISTS vector",
		"CREATE TABLE IF NOT EXISTS products",
		"CREATE TABLE IF NOT EXISTS faqs",
		"CREATE TABLE IF NOT EXISTS kb_edges",
		"CREATE TABLE IF NOT EXISTS customers",
		"CREATE TABLE IF NOT EXISTS chat_sessions",
		"CREATE TABLE IF NOT EXISTS chat_messages",
		"CREATE TABLE IF NOT EXISTS orders",
		"CREATE TABLE IF NOT EXISTS payment_receipts",
		"CREATE TABLE IF NOT EXISTS tickets",
		"ix_tickets_kind_status",
		"ix_chat_messages_session_role",
	} {
		if !strings.Contains(joined, want) {
			t.Fatalf("missing DDL fragment %q", want)
		}
	}
}
