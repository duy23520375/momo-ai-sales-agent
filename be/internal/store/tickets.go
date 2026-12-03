package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
)

// Ticket là một dòng bảng tickets (warranty | approval).
type Ticket struct {
	ID        int64
	Code      string
	Kind      string
	OrderCode *string
	Status    string
	Priority  string
	Summary   string
	Payload   map[string]any
	Comments  []any
	CreatedAt *time.Time
}

// TicketColumns theo thứ tự ScanTicket.
const TicketColumns = "id, code, kind, order_code, status, priority, summary, payload, comments, created_at"

// ScanTicket đọc một dòng tickets; nil nếu không có.
func ScanTicket(row pgx.Row) (*Ticket, error) {
	var t Ticket
	var payload, comments []byte
	err := row.Scan(&t.ID, &t.Code, &t.Kind, &t.OrderCode, &t.Status, &t.Priority, &t.Summary, &payload, &comments, &t.CreatedAt)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, nil
		}
		return nil, err
	}
	t.Payload = DecodeObject(payload)
	if list, ok := DecodeAny(comments).([]any); ok {
		t.Comments = list
	} else {
		t.Comments = []any{}
	}
	return &t, nil
}

// CollectTickets đọc nhiều dòng tickets.
func CollectTickets(rows pgx.Rows, err error) ([]*Ticket, error) {
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []*Ticket
	for rows.Next() {
		t, err := ScanTicket(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, t)
	}
	return out, rows.Err()
}

// LockAwaitingApprovalTickets khóa (theo id tăng dần) các phiếu duyệt đang chờ của một đơn.
func LockAwaitingApprovalTickets(ctx context.Context, tx Querier, orderCode string) ([]*Ticket, error) {
	return CollectTickets(tx.Query(ctx, "SELECT "+TicketColumns+` FROM tickets
		WHERE kind = 'approval' AND status IN ('pending', 'open') AND order_code = $1
		ORDER BY id ASC FOR UPDATE`, orderCode))
}

// AdvisoryLockOrderPayment giữ khóa giao dịch pg_advisory_xact_lock(hashtext('order_payment:<code>')).
func AdvisoryLockOrderPayment(ctx context.Context, tx Querier, orderCode string) error {
	_, err := tx.Exec(ctx, "SELECT pg_advisory_xact_lock(hashtext($1))", "order_payment:"+orderCode)
	return err
}

// InsertTicket thêm phiếu rồi đặt code = <prefix>-%04d theo id (như Python flush 2 lần).
func InsertTicket(ctx context.Context, tx Querier, t *Ticket, prefix string) error {
	payload, _ := json.Marshal(nonNilMap(t.Payload))
	comments, _ := json.Marshal(nonNilList(t.Comments))
	if err := tx.QueryRow(ctx, `INSERT INTO tickets (code, kind, order_code, status, priority, summary, payload, comments)
		VALUES ('PENDING-' || substr(md5(random()::text), 1, 16), $1, $2, $3, $4, $5, $6::jsonb, $7::jsonb)
		RETURNING id, created_at`, t.Kind, t.OrderCode, t.Status, t.Priority, t.Summary, string(payload), string(comments),
	).Scan(&t.ID, &t.CreatedAt); err != nil {
		return err
	}
	t.Code = fmt.Sprintf("%s-%04d", prefix, t.ID)
	_, err := tx.Exec(ctx, "UPDATE tickets SET code = $2 WHERE id = $1", t.ID, t.Code)
	return err
}

// SaveTicket ghi lại các trường có thể đổi của phiếu.
func SaveTicket(ctx context.Context, tx Querier, t *Ticket) error {
	payload, _ := json.Marshal(nonNilMap(t.Payload))
	comments, _ := json.Marshal(nonNilList(t.Comments))
	_, err := tx.Exec(ctx, `UPDATE tickets SET order_code = $2, status = $3, priority = $4, summary = $5,
		payload = $6::jsonb, comments = $7::jsonb WHERE id = $1`, t.ID, t.OrderCode, t.Status, t.Priority, t.Summary, string(payload), string(comments))
	return err
}

func nonNilList(l []any) []any {
	if l == nil {
		return []any{}
	}
	return l
}

// LockOrderByCode đọc đơn theo mã với FOR UPDATE; nil nếu không có.
func LockOrderByCode(ctx context.Context, tx Querier, code string) (*Order, error) {
	return ScanOrder(tx.QueryRow(ctx, "SELECT "+OrderColumns+" FROM orders WHERE order_code = $1 FOR UPDATE", code))
}

// GetOrderByCode đọc đơn theo mã (không khóa).
func GetOrderByCode(ctx context.Context, db Querier, code string) (*Order, error) {
	return ScanOrder(db.QueryRow(ctx, "SELECT "+OrderColumns+" FROM orders WHERE order_code = $1", code))
}

// SaveOrderStatus ghi payment_status/order_status (và tổng tiền) của đơn.
func SaveOrderStatus(ctx context.Context, tx Querier, o *Order) error {
	_, err := tx.Exec(ctx, `UPDATE orders SET payment_status = $2, order_status = $3, subtotal = $4,
		discount = $5, total = $6 WHERE id = $1`, o.ID, o.PaymentStatus, o.OrderStatus, o.Subtotal, o.Discount, o.Total)
	return err
}

// Receipt là một dòng payment_receipts.
type Receipt struct {
	ID         int64
	OrderCode  string
	TxRef      string
	Amount     int64
	Content    string
	RiskStatus string
	RiskReason string
	CreatedAt  *time.Time
}

// GetReceiptByTxRef đọc biên lai theo tx_ref; nil nếu không có.
func GetReceiptByTxRef(ctx context.Context, db Querier, txRef string) (*Receipt, error) {
	var r Receipt
	err := db.QueryRow(ctx, `SELECT id, order_code, tx_ref, amount, content, risk_status, risk_reason, created_at
		FROM payment_receipts WHERE tx_ref = $1 LIMIT 1`, txRef).Scan(
		&r.ID, &r.OrderCode, &r.TxRef, &r.Amount, &r.Content, &r.RiskStatus, &r.RiskReason, &r.CreatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &r, nil
}

// InsertReceiptIfNew chèn biên lai với ON CONFLICT (tx_ref) DO NOTHING; false nếu đã tồn tại.
func InsertReceiptIfNew(ctx context.Context, tx Querier, r Receipt) (bool, error) {
	var id int64
	err := tx.QueryRow(ctx, `INSERT INTO payment_receipts (order_code, tx_ref, amount, content, risk_status, risk_reason)
		VALUES ($1, $2, $3, $4, $5, $6) ON CONFLICT (tx_ref) DO NOTHING RETURNING id`,
		r.OrderCode, r.TxRef, r.Amount, r.Content, r.RiskStatus, r.RiskReason).Scan(&id)
	if errors.Is(err, pgx.ErrNoRows) {
		return false, nil
	}
	return err == nil, err
}

// JSONInt đọc số nguyên từ giá trị JSON đã giải mã (json.Number/float64/int64).
func JSONInt(v any) (int64, bool) {
	switch x := v.(type) {
	case json.Number:
		n, err := x.Int64()
		return n, err == nil
	case float64:
		if x == float64(int64(x)) {
			return int64(x), true
		}
	case int64:
		return x, true
	case int:
		return int64(x), true
	}
	return 0, false
}

// Truthy mô phỏng bool(x) của Python cho giá trị JSON.
func Truthy(v any) bool {
	switch x := v.(type) {
	case nil:
		return false
	case bool:
		return x
	case string:
		return x != ""
	case json.Number:
		f, _ := x.Float64()
		return f != 0
	case float64:
		return x != 0
	case int64:
		return x != 0
	case int:
		return x != 0
	case []any:
		return len(x) > 0
	case []string:
		// Quote.Warnings là []string{} khi không có cảnh báo; thiếu nhánh này thì giỏ nháp hợp lệ bị coi là có lỗi.
		return len(x) > 0
	case map[string]any:
		return len(x) > 0
	}
	return true
}
