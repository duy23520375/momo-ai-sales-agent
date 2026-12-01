package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
)

// PyISO định dạng thời gian như datetime.isoformat() của Python với datetime UTC từ asyncpg:
// micro giây chỉ xuất hiện khi khác 0, múi giờ "+00:00".
func PyISO(t time.Time) string {
	u := t.UTC()
	base := u.Format("2006-01-02T15:04:05")
	if us := u.Nanosecond() / 1000; us != 0 {
		base += fmt.Sprintf(".%06d", us)
	}
	return base + "+00:00"
}

// PyISOPtr trả nil khi t nil.
func PyISOPtr(t *time.Time) *string {
	if t == nil {
		return nil
	}
	s := PyISO(*t)
	return &s
}

// Customer là một dòng bảng customers.
type Customer struct {
	ID           int64
	Name         string
	Phone        string
	Email        *string
	CustomerType string
	Profile      map[string]any
	PasswordHash *string
	CreatedAt    *time.Time
}

const customerColumns = "id, name, phone, email, customer_type, profile, password_hash, created_at"

func scanCustomer(row pgx.Row) (*Customer, error) {
	var c Customer
	var profile []byte
	if err := row.Scan(&c.ID, &c.Name, &c.Phone, &c.Email, &c.CustomerType, &profile, &c.PasswordHash, &c.CreatedAt); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, nil
		}
		return nil, err
	}
	c.Profile = DecodeObject(profile)
	return &c, nil
}

// GetCustomer đọc khách theo id; nil nếu không có.
func GetCustomer(ctx context.Context, db Querier, id int64) (*Customer, error) {
	return scanCustomer(db.QueryRow(ctx, "SELECT "+customerColumns+" FROM customers WHERE id = $1", id))
}

// GetCustomersByIDs đọc nhiều khách trong 1 câu truy vấn (tránh N+1 ở trang quản trị).
func GetCustomersByIDs(ctx context.Context, db Querier, ids []int64) (map[int64]*Customer, error) {
	out := map[int64]*Customer{}
	if len(ids) == 0 {
		return out, nil
	}
	rows, err := db.Query(ctx, "SELECT "+customerColumns+" FROM customers WHERE id = ANY($1)", ids)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		c, err := scanCustomer(rows)
		if err != nil {
			return nil, err
		}
		if c != nil {
			out[c.ID] = c
		}
	}
	return out, rows.Err()
}

// GetCustomerByPhone đọc khách theo SĐT; forUpdate khóa dòng trong transaction.
func GetCustomerByPhone(ctx context.Context, db Querier, phone string, forUpdate bool) (*Customer, error) {
	sql := "SELECT " + customerColumns + " FROM customers WHERE phone = $1"
	if forUpdate {
		sql += " FOR UPDATE"
	}
	return scanCustomer(db.QueryRow(ctx, sql, phone))
}

// InsertCustomer thêm khách và điền id, created_at.
func InsertCustomer(ctx context.Context, db Querier, c *Customer) error {
	profile, _ := json.Marshal(nonNilMap(c.Profile))
	return db.QueryRow(ctx, `INSERT INTO customers (name, phone, email, customer_type, profile, password_hash)
		VALUES ($1, $2, $3, $4, $5::jsonb, $6) RETURNING id, created_at`,
		c.Name, c.Phone, c.Email, c.CustomerType, string(profile), c.PasswordHash).Scan(&c.ID, &c.CreatedAt)
}

// UpdateCustomer ghi lại các trường có thể sửa.
func UpdateCustomer(ctx context.Context, db Querier, c *Customer) error {
	profile, _ := json.Marshal(nonNilMap(c.Profile))
	_, err := db.Exec(ctx, `UPDATE customers SET name = $2, email = $3, customer_type = $4, profile = $5::jsonb,
		password_hash = $6 WHERE id = $1`, c.ID, c.Name, c.Email, c.CustomerType, string(profile), c.PasswordHash)
	return err
}

func nonNilMap(m map[string]any) map[string]any {
	if m == nil {
		return map[string]any{}
	}
	return m
}

// CustomerOut là JSON hồ sơ khách (serialize_customer).
type CustomerOut struct {
	ID           int64   `json:"id"`
	Name         string  `json:"name"`
	Phone        string  `json:"phone"`
	Email        *string `json:"email"`
	CustomerType string  `json:"customer_type"`
	Address      any     `json:"address"`
	Company      any     `json:"company"`
	TaxID        any     `json:"tax_id"`
	Device       any     `json:"device"`
	CreatedAt    *string `json:"created_at"`
}

// Out chuyển Customer sang JSON. Pydantic CustomerOut khai báo str|None nên giá trị lạ
// không phải chuỗi sẽ làm Python lỗi 500; Go giữ nguyên giá trị.
func (c *Customer) Out() CustomerOut {
	return CustomerOut{
		ID: c.ID, Name: c.Name, Phone: c.Phone, Email: c.Email, CustomerType: c.CustomerType,
		Address: c.Profile["address"], Company: c.Profile["company"], TaxID: c.Profile["tax_id"],
		Device: c.Profile["device"], CreatedAt: PyISOPtr(c.CreatedAt),
	}
}

// Order là một dòng bảng orders.
type Order struct {
	ID                int64
	OrderCode         string
	CustomerID        *int64
	Items             json.RawMessage
	Subtotal          int64
	Discount          int64
	Total             int64
	PaymentMethod     string
	InstallmentMonths *int64
	PaymentStatus     string
	OrderStatus       string
	ShippingAddress   string
	CreatedAt         *time.Time
}

// OrderColumns theo thứ tự ScanOrder.
const OrderColumns = `id, order_code, customer_id, items, subtotal, discount, total, payment_method,
	installment_months, payment_status, order_status, shipping_address, created_at`

// ScanOrder đọc một dòng orders; nil nếu không có.
func ScanOrder(row pgx.Row) (*Order, error) {
	var o Order
	var items []byte
	err := row.Scan(&o.ID, &o.OrderCode, &o.CustomerID, &items, &o.Subtotal, &o.Discount, &o.Total,
		&o.PaymentMethod, &o.InstallmentMonths, &o.PaymentStatus, &o.OrderStatus, &o.ShippingAddress, &o.CreatedAt)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, nil
		}
		return nil, err
	}
	o.Items = CompactJSON(items, "[]")
	return &o, nil
}

// CollectOrders đọc nhiều dòng orders.
func CollectOrders(rows pgx.Rows, err error) ([]*Order, error) {
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []*Order
	for rows.Next() {
		o, err := ScanOrder(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, o)
	}
	return out, rows.Err()
}

// OrderOut là JSON đơn của khách (serialize_order).
type OrderOut struct {
	OrderCode         string          `json:"order_code"`
	Items             json.RawMessage `json:"items"`
	Subtotal          int64           `json:"subtotal"`
	Discount          int64           `json:"discount"`
	Total             int64           `json:"total"`
	PaymentMethod     string          `json:"payment_method"`
	InstallmentMonths *int64          `json:"installment_months"`
	PaymentStatus     string          `json:"payment_status"`
	OrderStatus       string          `json:"order_status"`
	ShippingAddress   string          `json:"shipping_address"`
	CreatedAt         *string         `json:"created_at"`
}

// Out chuyển Order sang JSON.
func (o *Order) Out() OrderOut {
	items := o.Items
	if len(items) == 0 || string(items) == "null" {
		items = json.RawMessage("[]")
	}
	return OrderOut{
		OrderCode: o.OrderCode, Items: items, Subtotal: o.Subtotal, Discount: o.Discount, Total: o.Total,
		PaymentMethod: o.PaymentMethod, InstallmentMonths: o.InstallmentMonths, PaymentStatus: o.PaymentStatus,
		OrderStatus: o.OrderStatus, ShippingAddress: o.ShippingAddress, CreatedAt: PyISOPtr(o.CreatedAt),
	}
}

// ListCustomerOrders trả tối đa limit đơn mới nhất của khách.
func ListCustomerOrders(ctx context.Context, db Querier, customerID int64, limit int) ([]OrderOut, error) {
	orders, err := CollectOrders(db.Query(ctx, "SELECT "+OrderColumns+
		" FROM orders WHERE customer_id = $1 ORDER BY id DESC LIMIT $2", customerID, limit))
	if err != nil {
		return nil, err
	}
	out := make([]OrderOut, len(orders))
	for i, o := range orders {
		out[i] = o.Out()
	}
	return out, nil
}
