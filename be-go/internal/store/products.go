package store

import (
	"bytes"
	"context"
	"encoding/json"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

// Querier là phần chung của *pgxpool.Pool, *pgxpool.Conn và pgx.Tx.
type Querier interface {
	Exec(ctx context.Context, sql string, args ...any) (pgconn.CommandTag, error)
	Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error)
	QueryRow(ctx context.Context, sql string, args ...any) pgx.Row
	SendBatch(ctx context.Context, b *pgx.Batch) pgx.BatchResults
}

// Product là một dòng bảng products (không đọc cột embedding).
type Product struct {
	SKU                  string
	Name                 string
	Category             string
	Brand                string
	Price                int64
	Stock                int64
	WarrantyMonths       int64
	Description          string
	Specs                json.RawMessage
	WholesaleMinQty      int64
	WholesaleDiscountPct int64
	ImageURL             *string
}

// ProductColumns là danh sách cột theo đúng thứ tự ScanProduct đọc.
const ProductColumns = `sku, name, category, brand, price, stock, warranty_months, description,
	specs, wholesale_min_qty, wholesale_discount_pct, image_url`

// ScanProduct đọc một dòng theo ProductColumns.
func ScanProduct(row pgx.Row) (Product, error) {
	var p Product
	var specs []byte
	err := row.Scan(&p.SKU, &p.Name, &p.Category, &p.Brand, &p.Price, &p.Stock, &p.WarrantyMonths,
		&p.Description, &specs, &p.WholesaleMinQty, &p.WholesaleDiscountPct, &p.ImageURL)
	if err != nil {
		return p, err
	}
	p.Specs = CompactJSON(specs, "{}")
	return p, nil
}

// CollectProducts đọc hết rows thành slice Product.
func CollectProducts(rows pgx.Rows, err error) ([]Product, error) {
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Product
	for rows.Next() {
		p, err := ScanProduct(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, p)
	}
	return out, rows.Err()
}

// SpecsMap giải mã specs với UseNumber để phân biệt int/float như Python.
func (p Product) SpecsMap() map[string]any {
	return DecodeObject(p.Specs)
}

// DecodeObject giải mã JSON object (UseNumber); trả map rỗng nếu không phải object.
func DecodeObject(raw []byte) map[string]any {
	out := map[string]any{}
	if len(raw) == 0 {
		return out
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	var v any
	if dec.Decode(&v) != nil {
		return out
	}
	if m, ok := v.(map[string]any); ok {
		return m
	}
	return out
}

// DecodeAny giải mã JSON bất kỳ (UseNumber).
func DecodeAny(raw []byte) any {
	if len(raw) == 0 {
		return nil
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	var v any
	if dec.Decode(&v) != nil {
		return nil
	}
	return v
}

// CompactJSON bỏ khoảng trắng khỏi JSON text của Postgres; fallback khi rỗng/không hợp lệ.
func CompactJSON(raw []byte, fallback string) json.RawMessage {
	if len(raw) == 0 {
		return json.RawMessage(fallback)
	}
	var buf bytes.Buffer
	if json.Compact(&buf, raw) != nil {
		return json.RawMessage(fallback)
	}
	return json.RawMessage(buf.Bytes())
}

// TxStarter mở transaction (pgxpool.Pool, pgx.Conn).
type TxStarter interface {
	Begin(ctx context.Context) (pgx.Tx, error)
}
