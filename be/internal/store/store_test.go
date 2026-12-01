package store

import (
	"context"
	"fmt"
	"os"
	"strings"
	"testing"
	"time"
)

func TestNormalizePostgresDSN(t *testing.T) {
	dsn, isPooler, err := NormalizePostgresDSN(
		"postgresql+asyncpg://user:pw@ep-cool-pooler.ap-southeast-1.aws.neon.tech/neondb?ssl=require&statement_cache_size=0&uselibpqcompat=true",
	)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if !isPooler {
		t.Fatalf("expected isPooler=true for -pooler. host")
	}
	if !strings.HasPrefix(dsn, "postgresql://user:pw@ep-cool-pooler.") {
		t.Fatalf("unexpected normalized dsn: %s", dsn)
	}
	if !strings.Contains(dsn, "sslmode=require") {
		t.Fatalf("expected sslmode=require in %s", dsn)
	}
	if strings.Contains(dsn, "statement_cache_size") || strings.Contains(dsn, "uselibpqcompat") {
		t.Fatalf("expected asyncpg/libpq-compat params stripped in %s", dsn)
	}

	_, supaPooler, err := NormalizePostgresDSN("postgresql://postgres:pw@aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres")
	if err != nil || !supaPooler {
		t.Fatalf("expected isPooler=true for supabase pooler host, err=%v", err)
	}

	localDSN, localPooler, err := NormalizePostgresDSN("postgres://app:app@127.0.0.1:5433/techdesk_k0")
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if localPooler {
		t.Fatalf("expected localPooler=false")
	}
	if localDSN != "postgresql://app:app@127.0.0.1:5433/techdesk_k0" {
		t.Fatalf("got %q", localDSN)
	}
}

func TestSimpleProtocolJSONBWrites(t *testing.T) {
	rawDSN := strings.TrimSpace(os.Getenv("DATABASE_URL"))
	if rawDSN == "" {
		t.Skip("DATABASE_URL not set; skipping SimpleProtocol DB integration test")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()

	st, err := NewSimpleProtocol(ctx, rawDSN)
	if err != nil {
		t.Fatalf("NewSimpleProtocol: %v", err)
	}
	defer st.Close()
	if err := st.Ping(ctx); err != nil {
		t.Skipf("DB not reachable (%v); skipping SimpleProtocol DB integration test", err)
	}

	tx, err := st.Pool().Begin(ctx)
	if err != nil {
		t.Fatalf("Begin tx: %v", err)
	}
	defer func() { _ = tx.Rollback(context.Background()) }()

	phone := fmt.Sprintf("09%08d", time.Now().UnixNano()%100_000_000)
	cust := &Customer{
		Name:         "Khách SimpleProtocol",
		Phone:        phone,
		CustomerType: "retail",
		Profile:      map[string]any{"address": "123 Nguyễn Huệ", "device": "MacBook Pro"},
	}
	if err := InsertCustomer(ctx, tx, cust); err != nil {
		t.Fatalf("InsertCustomer under SimpleProtocol failed: %v", err)
	}
	cust.Profile["company"] = "TechDesk Co"
	if err := UpdateCustomer(ctx, tx, cust); err != nil {
		t.Fatalf("UpdateCustomer under SimpleProtocol failed: %v", err)
	}
	gotMap, err := GetCustomersByIDs(ctx, tx, []int64{cust.ID})
	if err != nil || gotMap[cust.ID] == nil || gotMap[cust.ID].Profile["company"] != "TechDesk Co" {
		t.Fatalf("GetCustomersByIDs failed: err=%v got=%+v", err, gotMap[cust.ID])
	}

	tk := &Ticket{
		Kind:     "approval",
		Status:   "pending",
		Priority: "normal",
		Summary:  "Kiểm tra SimpleProtocol JSONB",
		Payload:  map[string]any{"approval_kind": "b2b_discount", "requested_pct": 10},
		Comments: []any{map[string]any{"author": "agent", "text": "tạo mới"}},
	}
	if err := InsertTicket(ctx, tx, tk, "AP"); err != nil {
		t.Fatalf("InsertTicket under SimpleProtocol failed: %v", err)
	}
	tk.Status = "approved"
	if err := SaveTicket(ctx, tx, tk); err != nil {
		t.Fatalf("SaveTicket under SimpleProtocol failed: %v", err)
	}

	if _, err := tx.Exec(ctx, `INSERT INTO orders (order_code, customer_id, items, subtotal, discount, total,
		payment_method, payment_status, order_status, shipping_address)
		VALUES ('PENDING-' || substr(md5(random()::text), 1, 16), $1, $2::jsonb, 1890000, 0, 1890000, 'vietqr', 'pending', 'created', '1 Lê Lợi')`,
		cust.ID, `[{"sku":"KB-001","qty":1}]`); err != nil {
		t.Fatalf("INSERT orders JSONB under SimpleProtocol failed: %v", err)
	}
}
