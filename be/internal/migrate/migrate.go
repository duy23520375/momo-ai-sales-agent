// Package migrate khởi tạo và đồng bộ lược đồ PostgreSQL + pgvector (port 0001..0004 Alembic).
package migrate

import (
	"context"
	"fmt"

	"github.com/jackc/pgx/v5/pgconn"
)

// Execer đại diện kết nối PostgreSQL tối thiểu hỗ trợ thực thi DDL (pgxpool, Tx, store.Querier).
type Execer interface {
	Exec(ctx context.Context, sql string, arguments ...any) (pgconn.CommandTag, error)
}

var statements = []string{
	`CREATE EXTENSION IF NOT EXISTS vector`,
	`CREATE TABLE IF NOT EXISTS products (
		sku VARCHAR(32) PRIMARY KEY,
		name VARCHAR(255) NOT NULL,
		category VARCHAR(120) NOT NULL,
		brand VARCHAR(120) NOT NULL,
		price BIGINT NOT NULL,
		stock INTEGER NOT NULL DEFAULT 0,
		warranty_months INTEGER NOT NULL DEFAULT 12,
		description TEXT NOT NULL DEFAULT '',
		specs JSONB NOT NULL DEFAULT '{}'::jsonb,
		wholesale_min_qty INTEGER NOT NULL DEFAULT 10,
		wholesale_discount_pct INTEGER NOT NULL DEFAULT 5,
		image_url VARCHAR(512),
		embedding vector(384),
		created_at TIMESTAMPTZ NOT NULL DEFAULT now()
	)`,
	`CREATE TABLE IF NOT EXISTS faqs (
		id SERIAL PRIMARY KEY,
		topic VARCHAR(64) NOT NULL,
		question TEXT NOT NULL,
		answer TEXT NOT NULL,
		embedding vector(384)
	)`,
	`CREATE INDEX IF NOT EXISTS ix_faqs_topic ON faqs (topic)`,
	`CREATE TABLE IF NOT EXISTS kb_edges (
		id SERIAL PRIMARY KEY,
		src_type VARCHAR(32) NOT NULL,
		src_id VARCHAR(64) NOT NULL,
		rel VARCHAR(64) NOT NULL,
		dst_type VARCHAR(32) NOT NULL,
		dst_id VARCHAR(64) NOT NULL
	)`,
	`CREATE INDEX IF NOT EXISTS ix_kb_edges_src ON kb_edges (src_type, src_id)`,
	`CREATE TABLE IF NOT EXISTS customers (
		id SERIAL PRIMARY KEY,
		name VARCHAR(255) NOT NULL,
		phone VARCHAR(32) NOT NULL UNIQUE,
		email VARCHAR(255),
		customer_type VARCHAR(32) NOT NULL DEFAULT 'retail',
		profile JSONB NOT NULL DEFAULT '{}'::jsonb,
		password_hash VARCHAR(255),
		created_at TIMESTAMPTZ NOT NULL DEFAULT now()
	)`,
	`ALTER TABLE customers ADD COLUMN IF NOT EXISTS password_hash VARCHAR(255)`,
	`CREATE TABLE IF NOT EXISTS chat_sessions (
		id VARCHAR(128) PRIMARY KEY,
		customer_id INTEGER REFERENCES customers(id),
		stage VARCHAR(32) NOT NULL DEFAULT 'consult',
		cart JSONB NOT NULL DEFAULT '[]'::jsonb,
		slots JSONB NOT NULL DEFAULT '{}'::jsonb,
		created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
		updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
	)`,
	`CREATE INDEX IF NOT EXISTS ix_chat_sessions_updated_at ON chat_sessions (updated_at)`,
	`CREATE INDEX IF NOT EXISTS ix_chat_sessions_customer_id ON chat_sessions (customer_id)`,
	`CREATE TABLE IF NOT EXISTS chat_messages (
		id SERIAL PRIMARY KEY,
		session_id VARCHAR(128) NOT NULL REFERENCES chat_sessions(id),
		role VARCHAR(32) NOT NULL,
		content TEXT NOT NULL,
		trace JSONB NOT NULL DEFAULT '{}'::jsonb,
		created_at TIMESTAMPTZ NOT NULL DEFAULT now()
	)`,
	`CREATE INDEX IF NOT EXISTS ix_chat_messages_session_id ON chat_messages (session_id)`,
	`CREATE INDEX IF NOT EXISTS ix_chat_messages_session_role ON chat_messages (session_id, role)`,
	`CREATE TABLE IF NOT EXISTS orders (
		id SERIAL PRIMARY KEY,
		order_code VARCHAR(32) NOT NULL UNIQUE,
		customer_id INTEGER REFERENCES customers(id),
		items JSONB NOT NULL DEFAULT '[]'::jsonb,
		subtotal BIGINT NOT NULL,
		discount BIGINT NOT NULL DEFAULT 0,
		total BIGINT NOT NULL,
		payment_method VARCHAR(32) NOT NULL DEFAULT 'vietqr',
		installment_months INTEGER,
		payment_status VARCHAR(32) NOT NULL DEFAULT 'pending',
		order_status VARCHAR(32) NOT NULL DEFAULT 'created',
		shipping_address TEXT NOT NULL DEFAULT '',
		created_at TIMESTAMPTZ NOT NULL DEFAULT now()
	)`,
	`CREATE INDEX IF NOT EXISTS ix_orders_customer_id ON orders (customer_id)`,
	`CREATE INDEX IF NOT EXISTS ix_orders_payment_status ON orders (payment_status)`,
	`CREATE TABLE IF NOT EXISTS payment_receipts (
		id SERIAL PRIMARY KEY,
		order_code VARCHAR(32) NOT NULL,
		tx_ref VARCHAR(128) NOT NULL UNIQUE,
		amount BIGINT NOT NULL,
		content TEXT NOT NULL DEFAULT '',
		risk_status VARCHAR(32) NOT NULL DEFAULT 'valid',
		risk_reason TEXT NOT NULL DEFAULT '',
		created_at TIMESTAMPTZ NOT NULL DEFAULT now()
	)`,
	`CREATE INDEX IF NOT EXISTS ix_payment_receipts_order_code ON payment_receipts (order_code)`,
	`CREATE TABLE IF NOT EXISTS tickets (
		id SERIAL PRIMARY KEY,
		code VARCHAR(32) NOT NULL UNIQUE,
		kind VARCHAR(32) NOT NULL,
		order_code VARCHAR(32),
		status VARCHAR(32) NOT NULL DEFAULT 'open',
		priority VARCHAR(32) NOT NULL DEFAULT 'normal',
		summary TEXT NOT NULL,
		payload JSONB NOT NULL DEFAULT '{}'::jsonb,
		comments JSONB NOT NULL DEFAULT '[]'::jsonb,
		created_at TIMESTAMPTZ NOT NULL DEFAULT now()
	)`,
	`CREATE INDEX IF NOT EXISTS ix_tickets_kind_status ON tickets (kind, status)`,
	`CREATE INDEX IF NOT EXISTS ix_tickets_order_code ON tickets (order_code)`,
	`UPDATE products AS product
		SET image_url = '/products/' || product.sku || '.webp'
		FROM (VALUES
			('keyboard', ARRAY['KB-001', 'KB-002', 'KB-003', 'KB-004', 'KB-005']),
			('mouse', ARRAY['MS-001', 'MS-002', 'MS-003', 'MS-004', 'MS-005']),
			('hub', ARRAY['HUB-001', 'HUB-002', 'HUB-003', 'HUB-004', 'HUB-005']),
			('charger', ARRAY['CHG-001', 'CHG-002', 'CHG-003', 'CBL-001', 'CBL-002']),
			('headphone', ARRAY['HP-001', 'HP-002', 'HP-003', 'HP-004', 'HP-005']),
			('lamp', ARRAY['LMP-001', 'LMP-002', 'LMP-003', 'LMP-004', 'LMP-005']),
			('deskmat', ARRAY['WR-001', 'WR-002', 'PAD-001', 'PAD-002', 'PAD-003']),
			('stand', ARRAY['ST-001', 'ST-002', 'ARM-001', 'ARM-002', 'ARM-003']),
			('webcam', ARRAY['CAM-001', 'CAM-002', 'CAM-003', 'MIC-001', 'MIC-002']),
			('organizer', ARRAY['ORG-001', 'ORG-002', 'ORG-003', 'CLN-001', 'CLN-002'])
		) AS legacy(category_slug, skus)
		WHERE product.sku = ANY(legacy.skus)
		  AND product.image_url = '/products/cat-' || legacy.category_slug || '.webp'`,
}

// Statements trả về bản sao danh sách DDL idempotent (dùng cho kiểm thử).
func Statements() []string {
	out := make([]string, len(statements))
	copy(out, statements)
	return out
}

// EnsureSchema bảo đảm toàn bộ bảng, cột và index đều tồn tại an toàn khi khởi động.
func EnsureSchema(ctx context.Context, db Execer) error {
	for i, stmt := range statements {
		if _, err := db.Exec(ctx, stmt); err != nil {
			return fmt.Errorf("migrate statement %d: %w", i, err)
		}
	}
	return nil
}
