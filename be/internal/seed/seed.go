// Package seed nạp bộ dữ liệu giả lập JSON trong be/data/ + vector 384d vào PostgreSQL (port scripts/seed.py).
package seed

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"techdesk.local/be/internal/auth"
	"techdesk.local/be/internal/store"
)

const batchSize = 32

// PassageEmbedder nhúng batch văn bản thành vector 384d (kind="passage").
type PassageEmbedder interface {
	Embed(ctx context.Context, texts []string, kind string) ([][]float32, error)
}

type productRow struct {
	SKU                  string         `json:"sku"`
	Name                 string         `json:"name"`
	Category             string         `json:"category"`
	Brand                string         `json:"brand"`
	Price                int64          `json:"price"`
	Stock                int            `json:"stock"`
	WarrantyMonths       int            `json:"warranty_months"`
	Description          string         `json:"description"`
	Specs                map[string]any `json:"specs"`
	WholesaleMinQty      int            `json:"wholesale_min_qty"`
	WholesaleDiscountPct int            `json:"wholesale_discount_pct"`
	ImageURL             *string        `json:"image_url"`
}

type faqRow struct {
	Topic    string `json:"topic"`
	Question string `json:"question"`
	Answer   string `json:"answer"`
}

type edgeRow struct {
	SrcType     string `json:"src_type"`
	SrcID       string `json:"src_id"`
	SrcFAQIndex *int   `json:"src_faq_index"`
	Rel         string `json:"rel"`
	DstType     string `json:"dst_type"`
	DstID       string `json:"dst_id"`
	DstFAQIndex *int   `json:"dst_faq_index"`
}

type customerRow struct {
	Name         string         `json:"name"`
	Phone        string         `json:"phone"`
	Email        *string        `json:"email"`
	CustomerType string         `json:"customer_type"`
	Profile      map[string]any `json:"profile"`
	PasswordHash *string        `json:"password_hash"`
}

type orderRow struct {
	OrderCode         string `json:"order_code"`
	CustomerPhone     string `json:"customer_phone"`
	Items             []any  `json:"items"`
	Subtotal          int64  `json:"subtotal"`
	Discount          int64  `json:"discount"`
	Total             int64  `json:"total"`
	PaymentMethod     string `json:"payment_method"`
	InstallmentMonths *int   `json:"installment_months"`
	PaymentStatus     string `json:"payment_status"`
	OrderStatus       string `json:"order_status"`
	ShippingAddress   string `json:"shipping_address"`
	DaysAgo           *int   `json:"days_ago"`
}

type receiptRow struct {
	OrderCode  string `json:"order_code"`
	TxRef      string `json:"tx_ref"`
	Amount     int64  `json:"amount"`
	Content    string `json:"content"`
	RiskStatus string `json:"risk_status"`
	RiskReason string `json:"risk_reason"`
}

type ticketRow struct {
	Code      string         `json:"code"`
	Kind      string         `json:"kind"`
	OrderCode *string        `json:"order_code"`
	Status    string         `json:"status"`
	Priority  string         `json:"priority"`
	Summary   string         `json:"summary"`
	Payload   map[string]any `json:"payload"`
	Comments  []any          `json:"comments"`
}

// Summary tóm tắt số bản ghi vừa nạp.
type Summary struct {
	Products  int
	FAQs      int
	Edges     int
	Customers int
	Orders    int
	Receipts  int
	Tickets   int
}

func loadJSON[T any](dataDir, name string) ([]T, error) {
	raw, err := os.ReadFile(filepath.Join(dataDir, name))
	if os.IsNotExist(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var out []T
	if err := json.Unmarshal(raw, &out); err != nil {
		return nil, fmt.Errorf("parse %s: %w", name, err)
	}
	return out, nil
}

func embedBatched(ctx context.Context, emb PassageEmbedder, texts []string) ([][]float32, error) {
	if len(texts) == 0 {
		return nil, nil
	}
	vecs := make([][]float32, 0, len(texts))
	for i := 0; i < len(texts); i += batchSize {
		end := i + batchSize
		if end > len(texts) {
			end = len(texts)
		}
		batch, err := emb.Embed(ctx, texts[i:end], "passage")
		if err != nil {
			return nil, err
		}
		vecs = append(vecs, batch...)
	}
	return vecs, nil
}

// BuildProductPassage ghép chuỗi văn bản sản phẩm để nhúng vector (khớp seed.py).
func BuildProductPassage(name, category, brand, description string, specs map[string]any) string {
	if specs == nil {
		specs = map[string]any{}
	}
	specsJSON, _ := json.Marshal(specs)
	return fmt.Sprintf("%s | %s | %s | %s | %s", name, category, brand, description, string(specsJSON))
}

// Run xóa sạch dữ liệu cũ và nạp lại toàn bộ bộ dữ liệu giả lập từ dataDir.
func Run(ctx context.Context, pool *pgxpool.Pool, emb PassageEmbedder, dataDir, demoCustomerPassword string) (Summary, error) {
	products, err := loadJSON[productRow](dataDir, "products.json")
	if err != nil {
		return Summary{}, err
	}
	faqs, err := loadJSON[faqRow](dataDir, "faqs.json")
	if err != nil {
		return Summary{}, err
	}
	edges, err := loadJSON[edgeRow](dataDir, "edges.json")
	if err != nil {
		return Summary{}, err
	}
	customers, err := loadJSON[customerRow](dataDir, "customers.json")
	if err != nil {
		return Summary{}, err
	}
	orders, err := loadJSON[orderRow](dataDir, "orders.json")
	if err != nil {
		return Summary{}, err
	}
	receipts, err := loadJSON[receiptRow](dataDir, "payment_receipts.json")
	if err != nil {
		return Summary{}, err
	}
	tickets, err := loadJSON[ticketRow](dataDir, "tickets.json")
	if err != nil {
		return Summary{}, err
	}

	prodTexts := make([]string, len(products))
	for i, p := range products {
		prodTexts[i] = BuildProductPassage(p.Name, p.Category, p.Brand, p.Description, p.Specs)
	}
	faqTexts := make([]string, len(faqs))
	for i, f := range faqs {
		faqTexts[i] = f.Question + "\n" + f.Answer
	}
	prodVecs, err := embedBatched(ctx, emb, prodTexts)
	if err != nil {
		return Summary{}, fmt.Errorf("embed products: %w", err)
	}
	faqVecs, err := embedBatched(ctx, emb, faqTexts)
	if err != nil {
		return Summary{}, fmt.Errorf("embed faqs: %w", err)
	}

	demoPass := strings.TrimSpace(demoCustomerPassword)
	nowUTC := time.Now().UTC()

	err = pgx.BeginFunc(ctx, pool, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, `TRUNCATE TABLE chat_messages, chat_sessions, payment_receipts,
			orders, tickets, customers, kb_edges, faqs, products RESTART IDENTITY CASCADE`); err != nil {
			return err
		}

		for i, p := range products {
			specs := p.Specs
			if specs == nil {
				specs = map[string]any{}
			}
			specsJSON, _ := json.Marshal(specs)
			if _, err := tx.Exec(ctx, `INSERT INTO products
				(sku, name, category, brand, price, stock, warranty_months, description, specs,
				 wholesale_min_qty, wholesale_discount_pct, image_url, embedding)
				VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10, $11, $12, ($13::text)::vector)`,
				p.SKU, p.Name, p.Category, p.Brand, p.Price, p.Stock, p.WarrantyMonths, p.Description,
				string(specsJSON), p.WholesaleMinQty, p.WholesaleDiscountPct, p.ImageURL, store.VectorLiteral(prodVecs[i]),
			); err != nil {
				return fmt.Errorf("insert product %s: %w", p.SKU, err)
			}
		}

		faqIDs := make([]int64, len(faqs))
		for i, f := range faqs {
			if err := tx.QueryRow(ctx, `INSERT INTO faqs (topic, question, answer, embedding)
				VALUES ($1, $2, $3, ($4::text)::vector) RETURNING id`,
				f.Topic, f.Question, f.Answer, store.VectorLiteral(faqVecs[i]),
			).Scan(&faqIDs[i]); err != nil {
				return fmt.Errorf("insert faq %d: %w", i, err)
			}
		}

		for i, e := range edges {
			srcID := e.SrcID
			if srcID == "" && e.SrcFAQIndex != nil && *e.SrcFAQIndex >= 0 && *e.SrcFAQIndex < len(faqIDs) {
				srcID = fmt.Sprint(faqIDs[*e.SrcFAQIndex])
			}
			dstID := e.DstID
			if dstID == "" && e.DstFAQIndex != nil && *e.DstFAQIndex >= 0 && *e.DstFAQIndex < len(faqIDs) {
				dstID = fmt.Sprint(faqIDs[*e.DstFAQIndex])
			}
			if _, err := tx.Exec(ctx, `INSERT INTO kb_edges (src_type, src_id, rel, dst_type, dst_id)
				VALUES ($1, $2, $3, $4, $5)`,
				e.SrcType, srcID, e.Rel, e.DstType, dstID,
			); err != nil {
				return fmt.Errorf("insert kb_edge %d: %w", i, err)
			}
		}

		phoneToCustomerID := map[string]int64{}
		for _, c := range customers {
			prof := c.Profile
			if prof == nil {
				prof = map[string]any{}
			}
			profJSON, _ := json.Marshal(prof)
			ctype := c.CustomerType
			if ctype == "" {
				ctype = "retail"
			}
			pwdHash := c.PasswordHash
			if demoPass != "" && (pwdHash == nil || *pwdHash == "") {
				h, err := auth.HashPassword(demoPass)
				if err != nil {
					return err
				}
				pwdHash = &h
			}
			var cid int64
			if err := tx.QueryRow(ctx, `INSERT INTO customers
				(name, phone, email, customer_type, profile, password_hash)
				VALUES ($1, $2, $3, $4, $5::jsonb, $6) RETURNING id`,
				c.Name, c.Phone, c.Email, ctype, string(profJSON), pwdHash,
			).Scan(&cid); err != nil {
				return fmt.Errorf("insert customer %s: %w", c.Phone, err)
			}
			phoneToCustomerID[c.Phone] = cid
		}

		for _, o := range orders {
			items := o.Items
			if items == nil {
				items = []any{}
			}
			itemsJSON, _ := json.Marshal(items)
			var cid *int64
			if id, ok := phoneToCustomerID[o.CustomerPhone]; ok {
				cid = &id
			}
			createdAt := nowUTC
			if o.DaysAgo != nil {
				createdAt = nowUTC.AddDate(0, 0, -*o.DaysAgo)
			}
			if _, err := tx.Exec(ctx, `INSERT INTO orders
				(order_code, customer_id, items, subtotal, discount, total, payment_method,
				 installment_months, payment_status, order_status, shipping_address, created_at)
				VALUES ($1, $2, $3::jsonb, $4, $5, $6, $7, $8, $9, $10, $11, $12)`,
				o.OrderCode, cid, string(itemsJSON), o.Subtotal, o.Discount, o.Total, o.PaymentMethod,
				o.InstallmentMonths, o.PaymentStatus, o.OrderStatus, o.ShippingAddress, createdAt,
			); err != nil {
				return fmt.Errorf("insert order %s: %w", o.OrderCode, err)
			}
		}

		for _, r := range receipts {
			if _, err := tx.Exec(ctx, `INSERT INTO payment_receipts
				(order_code, tx_ref, amount, content, risk_status, risk_reason)
				VALUES ($1, $2, $3, $4, $5, $6)`,
				r.OrderCode, r.TxRef, r.Amount, r.Content, r.RiskStatus, r.RiskReason,
			); err != nil {
				return fmt.Errorf("insert receipt %s: %w", r.TxRef, err)
			}
		}

		for _, t := range tickets {
			payload := t.Payload
			if payload == nil {
				payload = map[string]any{}
			}
			comments := t.Comments
			if comments == nil {
				comments = []any{}
			}
			payloadJSON, _ := json.Marshal(payload)
			commentsJSON, _ := json.Marshal(comments)
			if _, err := tx.Exec(ctx, `INSERT INTO tickets
				(code, kind, order_code, status, priority, summary, payload, comments)
				VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, $8::jsonb)`,
				t.Code, t.Kind, t.OrderCode, t.Status, t.Priority, t.Summary, string(payloadJSON), string(commentsJSON),
			); err != nil {
				return fmt.Errorf("insert ticket %s: %w", t.Code, err)
			}
		}
		return nil
	})
	if err != nil {
		return Summary{}, err
	}
	return Summary{
		Products:  len(products),
		FAQs:      len(faqs),
		Edges:     len(edges),
		Customers: len(customers),
		Orders:    len(orders),
		Receipts:  len(receipts),
		Tickets:   len(tickets),
	}, nil
}
