package approvals

import (
	"context"
	"errors"
	"fmt"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"techdesk.local/be-go/internal/business"
	"techdesk.local/be-go/internal/payments"
	"techdesk.local/be-go/internal/sessions"
	"techdesk.local/be-go/internal/store"
)

// HTTPError là lỗi mang mã HTTP (HTTPException của FastAPI).
type HTTPError struct {
	Status int
	Detail string
}

func (e *HTTPError) Error() string { return e.Detail }

func httpErr(status int, format string, a ...any) *HTTPError {
	return &HTTPError{Status: status, Detail: fmt.Sprintf(format, a...)}
}

// Serialize port _serialize_approval (ApprovalItemOut).
func Serialize(t *store.Ticket) map[string]any {
	created := business.PyISOTime(time.Now())
	if t.CreatedAt != nil {
		created = store.PyISO(*t.CreatedAt)
	}
	var oc, transfer any
	if t.OrderCode != nil {
		oc = *t.OrderCode
	}
	if store.Truthy(t.Payload[payments.UnmatchedTransferKey]) {
		transfer = t.Payload["transfer"]
	}
	comments := t.Comments
	if comments == nil {
		comments = []any{}
	}
	return map[string]any{
		"id": t.ID, "code": t.Code, "approval_kind": kindOf(t), "order_code": oc, "status": t.Status,
		"priority": t.Priority, "summary": t.Summary,
		"requested_discount_pct": t.Payload["requested_discount_pct"],
		"approved_discount_pct":  t.Payload["approved_discount_pct"],
		"reviewer_note":          t.Payload["reviewer_note"], "reviewed_at": t.Payload["reviewed_at"],
		"comments": comments, "created_at": created, "transfer": transfer,
		"candidate_transfers": nonNil(listOf(t.Payload["candidate_transfers"])),
		"candidate_orders":    nonNil(listOf(t.Payload["candidate_orders"])),
	}
}

func nonNil(l []any) []any {
	if l == nil {
		return []any{}
	}
	return l
}

// DropStaleCandidates port _drop_stale_candidates.
func DropStaleCandidates(ctx context.Context, db store.Querier, items []map[string]any) error {
	apCodes, orderCodes := map[string]bool{}, map[string]bool{}
	for _, it := range items {
		for _, c := range listOf(it["candidate_transfers"]) {
			if m, ok := c.(map[string]any); ok && store.Truthy(m["approval_code"]) {
				apCodes[business.PyStr(m["approval_code"])] = true
			}
		}
		for _, c := range listOf(it["candidate_orders"]) {
			if m, ok := c.(map[string]any); ok && store.Truthy(m["order_code"]) {
				orderCodes[business.PyStr(m["order_code"])] = true
			}
		}
	}
	open := map[string]bool{}
	if len(apCodes) > 0 {
		rows, err := db.Query(ctx, "SELECT code FROM tickets WHERE kind = 'approval' AND code = ANY($1) AND status IN ('pending','open')", sortedKeys(apCodes))
		if err != nil {
			return err
		}
		for rows.Next() {
			var c string
			if err := rows.Scan(&c); err != nil {
				rows.Close()
				return err
			}
			open[c] = true
		}
		if err := rows.Err(); err != nil {
			rows.Close()
			return err
		}
		rows.Close()
	}
	pending := map[string]bool{}
	if len(orderCodes) > 0 {
		rows, err := db.Query(ctx, "SELECT order_code FROM orders WHERE order_code = ANY($1) AND payment_status = 'pending' AND order_status = 'created'", sortedKeys(orderCodes))
		if err != nil {
			return err
		}
		for rows.Next() {
			var c string
			if err := rows.Scan(&c); err != nil {
				rows.Close()
				return err
			}
			pending[c] = true
		}
		if err := rows.Err(); err != nil {
			rows.Close()
			return err
		}
		rows.Close()
	}
	claimByOrder := map[string]string{}
	if len(pending) > 0 {
		tickets, err := store.CollectTickets(db.Query(ctx, "SELECT "+store.TicketColumns+` FROM tickets WHERE kind = 'approval'
			AND status IN ('pending','open') AND order_code = ANY($1) ORDER BY id ASC`, sortedKeys(pending)))
		if err != nil {
			return err
		}
		for _, t := range tickets {
			if t.OrderCode != nil && pending[*t.OrderCode] && payments.IsOpenCustomerClaim(t) {
				if _, ok := claimByOrder[*t.OrderCode]; !ok {
					claimByOrder[*t.OrderCode] = t.Code
				}
			}
		}
	}
	for _, it := range items {
		transfers := []any{}
		for _, c := range listOf(it["candidate_transfers"]) {
			if m, ok := c.(map[string]any); ok {
				if s, ok := m["approval_code"].(string); ok && open[s] {
					transfers = append(transfers, m)
				}
			}
		}
		it["candidate_transfers"] = transfers
		orders := []any{}
		for _, c := range listOf(it["candidate_orders"]) {
			m, ok := c.(map[string]any)
			if !ok {
				continue
			}
			s, ok := m["order_code"].(string)
			if !ok || !pending[s] {
				continue
			}
			cp := copyMap(m)
			if claim, ok := claimByOrder[s]; ok {
				cp["claim_code"] = claim
			} else {
				cp["claim_code"] = nil
			}
			orders = append(orders, cp)
		}
		it["candidate_orders"] = orders
	}
	return nil
}

// List port GET /api/approvals.
func List(ctx context.Context, db store.Querier, status, kind *string, limit int64) (map[string]any, error) {
	out, _, err := ListWithTickets(ctx, db, status, kind, limit)
	return out, err
}

// ListWithTickets trả đồng thời JSON danh sách và các bản ghi Ticket đã nạp (tránh query lần 2 ở Admin).
func ListWithTickets(ctx context.Context, db store.Querier, status, kind *string, limit int64) (map[string]any, []*store.Ticket, error) {
	where := []string{"kind = 'approval'"}
	var args []any
	if status != nil && business.PyStrip(*status) != "" {
		s := strings.ToLower(business.PyStrip(*status))
		switch s {
		case "pending", "open":
			where = append(where, "status IN ('pending','open')")
		case "approved", "rejected":
			args = append(args, s)
			where = append(where, fmt.Sprintf("status = $%d", len(args)))
		default:
			return nil, nil, httpErr(400, "Trạng thái không hợp lệ (chỉ hỗ trợ pending | open | approved | rejected).")
		}
	}
	if kind != nil && business.PyStrip(*kind) != "" {
		norm := business.NormalizeApprovalKind(*kind)
		if norm == "" {
			return nil, nil, httpErr(400, "Loại yêu cầu không hợp lệ (b2b_discount | receipt_review | refund_exception).")
		}
		if norm == "b2b_discount" {
			where = append(where, "(payload->>'approval_kind' = 'b2b_discount' OR payload->>'approval_kind' IS NULL)")
		} else {
			args = append(args, norm)
			where = append(where, fmt.Sprintf("payload->>'approval_kind' = $%d", len(args)))
		}
	}
	cond := strings.Join(where, " AND ")
	var total int64
	if err := db.QueryRow(ctx, "SELECT count(id) FROM tickets WHERE "+cond, args...).Scan(&total); err != nil {
		return nil, nil, err
	}
	args = append(args, limit)
	tickets, err := store.CollectTickets(db.Query(ctx, "SELECT "+store.TicketColumns+" FROM tickets WHERE "+cond+
		fmt.Sprintf(" ORDER BY id DESC LIMIT $%d", len(args)), args...))
	if err != nil {
		return nil, nil, err
	}
	items := make([]map[string]any, len(tickets))
	for i, t := range tickets {
		items[i] = Serialize(t)
	}
	if err := DropStaleCandidates(ctx, db, items); err != nil {
		return nil, nil, err
	}
	list := make([]any, len(items))
	for i, it := range items {
		list[i] = it
	}
	return map[string]any{"items": list, "total": total}, tickets, nil
}

// DecisionInput là body ApprovalDecisionRequest.
type DecisionInput struct {
	ReviewerNote        *string
	ApprovedDiscountPct *int64
	AssignOrderCode     *string
}

func openCandidateTransferCodes(ctx context.Context, tx pgx.Tx, payload map[string]any) ([]string, error) {
	codes := map[string]bool{}
	for _, c := range listOf(payload["candidate_transfers"]) {
		if m, ok := c.(map[string]any); ok && store.Truthy(m["approval_code"]) {
			codes[business.PyStr(m["approval_code"])] = true
		}
	}
	if len(codes) == 0 {
		return nil, nil
	}
	rows, err := tx.Query(ctx, "SELECT code FROM tickets WHERE kind = 'approval' AND code = ANY($1) AND status IN ('pending','open')", sortedKeys(codes))
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []string
	for rows.Next() {
		var c string
		if err := rows.Scan(&c); err != nil {
			return nil, err
		}
		out = append(out, c)
	}
	sort.Strings(out)
	return out, rows.Err()
}

func settleUnmatchedTransfer(ctx context.Context, tx pgx.Tx, t *store.Ticket, transfer map[string]any, rawOrderCode *string, now string) ([]*store.Ticket, error) {
	orderCode := ""
	if rawOrderCode != nil && *rawOrderCode != "" {
		orderCode = payments.ExtractOrderCode(*rawOrderCode, "")
	}
	if orderCode == "" {
		return nil, httpErr(400, "Cần truyền assign_order_code (dạng DH-xxxx) để gán giao dịch chưa khớp vào đúng đơn hàng.")
	}
	amount, okAmt := business.StrictInt(transfer["amount"])
	txRef := ""
	if store.Truthy(transfer["tx_ref"]) {
		txRef = business.PyStr(transfer["tx_ref"])
	}
	if !okAmt || txRef == "" {
		return nil, httpErr(409, "Phiếu thiếu thông tin giao dịch, không thể gán tự động.")
	}
	if err := store.AdvisoryLockOrderPayment(ctx, tx, orderCode); err != nil {
		return nil, err
	}
	others, err := store.CollectTickets(tx.Query(ctx, "SELECT "+store.TicketColumns+` FROM tickets WHERE kind = 'approval'
		AND status IN ('pending','open') AND order_code = $1 AND id != $2 ORDER BY id ASC FOR UPDATE`, orderCode, t.ID))
	if err != nil {
		return nil, err
	}
	order, err := store.LockOrderByCode(ctx, tx, orderCode)
	if err != nil {
		return nil, err
	}
	if order == nil {
		return nil, httpErr(404, "Không tìm thấy đơn hàng %s.", orderCode)
	}
	prevOrder, prevPay := order.OrderStatus, order.PaymentStatus
	if closedOrder[prevOrder] {
		return nil, httpErr(409, "Đơn %s đã ở trạng thái %s; hãy từ chối phiếu và hoàn tiền cho khách.", orderCode, prevOrder)
	}
	if prevPay == "paid" {
		return nil, httpErr(409, "Đơn %s đã thanh toán trước đó; nếu đây là tiền chuyển dư hãy từ chối phiếu và hoàn tiền cho khách.", orderCode)
	}
	if order.Total != amount {
		return nil, httpErr(409, "Số tiền giao dịch %s lệch với tổng đơn %s (%s). Kiểm tra lại mã đơn trước khi gán.", vnd(amount), orderCode, vnd(order.Total))
	}
	order.PaymentStatus = "paid"
	if prevOrder == "created" {
		order.OrderStatus = "confirmed"
	}
	if err := store.SaveOrderStatus(ctx, tx, order); err != nil {
		return nil, err
	}
	t.OrderCode = &orderCode
	if _, err := tx.Exec(ctx, "UPDATE payment_receipts SET order_code = $2, risk_status = 'valid', risk_reason = $3 WHERE tx_ref = $1",
		txRef, orderCode, fmt.Sprintf("Chủ shop gán thủ công vào %s qua %s.", orderCode, t.Code)); err != nil {
		return nil, err
	}
	var settled []*store.Ticket
	for _, o := range others {
		if o.Payload["approval_kind"] != "receipt_review" || store.Truthy(o.Payload["excess_transfer"]) {
			continue
		}
		if prevPay == "review_required" {
			o.Comments = append(o.Comments, map[string]any{"text": fmt.Sprintf(
				"Đơn đã được gạch nợ bằng giao dịch %s qua %s; giữ phiếu mở để xử lý khoản chuyển trước đó.", txRef, t.Code), "created_at": now})
		} else {
			o.Status = "approved"
			o.Payload["reviewer_note"] = fmt.Sprintf("Tự động đóng: đã gán giao dịch %s qua %s", txRef, t.Code)
			o.Payload["reviewed_at"] = now
			o.Comments = append(o.Comments, map[string]any{"text": fmt.Sprintf("Đã đối chiếu và gạch nợ bằng giao dịch %s (%s).", txRef, t.Code), "created_at": now})
			settled = append(settled, o)
		}
		if err := store.SaveTicket(ctx, tx, o); err != nil {
			return nil, err
		}
	}
	return settled, nil
}

// Decide port _decide_approval. Trả (phản hồi, danh sách lời nhắn đã ghi).
func Decide(ctx context.Context, pool store.TxStarter, cfg sessions.Settings, rawCode, decision string, in *DecisionInput) (map[string]any, []Notice, error) {
	code := business.NormalizeApprovalCode(rawCode)
	if code == "" {
		return nil, nil, httpErr(400, "Mã yêu cầu duyệt phải có dạng AP-xxxx.")
	}
	var note any
	if in != nil && in.ReviewerNote != nil && business.PyStrip(*in.ReviewerNote) != "" {
		note = business.PyStrip(*in.ReviewerNote)
	}
	var out map[string]any
	var notices []Notice
	orderUpdated := false
	err := pgx.BeginFunc(ctx, pool, func(tx pgx.Tx) error {
		t, err := store.ScanTicket(tx.QueryRow(ctx, "SELECT "+store.TicketColumns+" FROM tickets WHERE code = $1 AND kind = 'approval' FOR UPDATE", code))
		if err != nil {
			return err
		}
		if t == nil {
			return httpErr(404, "Không tìm thấy yêu cầu duyệt %s.", code)
		}
		if !business.AwaitingApprovalStatuses[t.Status] {
			return httpErr(409, "Yêu cầu %s đã được xử lý trước đó (%s).", code, t.Status)
		}
		now := business.PyISOTime(time.Now())
		kind := kindOf(t)
		t.Payload["reviewer_note"] = note
		t.Payload["reviewed_at"] = now
		unmatched := store.Truthy(t.Payload[payments.UnmatchedTransferKey])
		if !unmatched && in != nil && in.AssignOrderCode != nil && *in.AssignOrderCode != "" {
			return httpErr(400, "assign_order_code chỉ dùng khi duyệt phiếu giao dịch chưa khớp (có trường transfer); %s không phải loại này.", code)
		}
		if decision == "approved" && kind == "receipt_review" && t.OrderCode != nil && *t.OrderCode != "" && payments.IsOpenCustomerClaim(t) {
			open, err := openCandidateTransferCodes(ctx, tx, t.Payload)
			if err != nil {
				return err
			}
			if len(open) > 0 {
				return httpErr(409, "Đơn %s còn khoản tiền chưa khớp đang chờ (%s). Hãy duyệt phiếu đó kèm {\"assign_order_code\": \"%s\"} để gắn tiền vào đơn; "+
					"nếu khoản đó không phải của đơn này, xử lý (từ chối/hoàn tiền) phiếu đó trước.", *t.OrderCode, strings.Join(open, ", "), *t.OrderCode)
			}
		}
		var settled []*store.Ticket
		if unmatched && decision == "approved" {
			transfer, _ := t.Payload["transfer"].(map[string]any)
			if transfer == nil {
				transfer = map[string]any{}
			}
			var raw *string
			if in != nil {
				raw = in.AssignOrderCode
			}
			if settled, err = settleUnmatchedTransfer(ctx, tx, t, transfer, raw, now); err != nil {
				return err
			}
			orderUpdated = true
		}
		var effectivePct *int64
		if decision == "approved" && kind == "b2b_discount" {
			var raw any
			if in != nil && in.ApprovedDiscountPct != nil {
				raw = *in.ApprovedDiscountPct
			} else {
				raw = t.Payload["requested_discount_pct"]
			}
			if raw == nil {
				return httpErr(400, "Cần nhập mức chiết khấu (1%%–50%%) khi duyệt phiếu chiết khấu sỉ.")
			}
			n, ok := business.PyInt(raw)
			if !ok {
				return fmt.Errorf("invalid requested_discount_pct %v", raw)
			}
			effectivePct = &n
			t.Payload["approved_discount_pct"] = n
		}
		label := "Đã từ chối"
		if decision == "approved" {
			label = "Đã duyệt"
		}
		comment := label
		if note != nil {
			comment = fmt.Sprintf("%s: %s", label, note)
		}
		t.Status = decision
		t.Comments = append(t.Comments, map[string]any{"text": comment, "created_at": now})

		switch {
		case unmatched:
		case kind == "b2b_discount" && decision == "approved" && effectivePct != nil && t.OrderCode != nil && *t.OrderCode != "":
			o, err := store.LockOrderByCode(ctx, tx, *t.OrderCode)
			if err != nil {
				return err
			}
			if o != nil && o.PaymentStatus == "pending" && !closedOrder[o.OrderStatus] {
				o.Discount, o.Total = business.DiscountedTotals(o.Subtotal, *effectivePct)
				if err := store.SaveOrderStatus(ctx, tx, o); err != nil {
					return err
				}
				orderUpdated = true
			}
		default:
			updates := business.OrderUpdatesForDecision(kind, decision)
			if len(updates) > 0 && t.OrderCode != nil && *t.OrderCode != "" {
				o, err := store.LockOrderByCode(ctx, tx, *t.OrderCode)
				if err != nil {
					return err
				}
				if o != nil {
					terminal := closedOrder[o.OrderStatus]
					excess := store.Truthy(t.Payload["excess_transfer"])
					if excess || (kind == "receipt_review" && (terminal || o.PaymentStatus == "paid" ||
						o.OrderStatus == "shipping" || o.OrderStatus == "delivered")) {
						orderUpdated = false
					} else {
						if kind == "refund_exception" && decision == "approved" && !terminal {
							if err := restoreStockOnce(ctx, tx, t, o); err != nil {
								return err
							}
						}
						if v, ok := updates["payment_status"]; ok {
							o.PaymentStatus = v
						}
						if v, ok := updates["order_status"]; ok {
							o.OrderStatus = v
						}
						if err := store.SaveOrderStatus(ctx, tx, o); err != nil {
							return err
						}
						orderUpdated = true
					}
				}
			}
		}
		if err := store.SaveTicket(ctx, tx, t); err != nil {
			return err
		}
		for _, d := range append([]*store.Ticket{t}, settled...) {
			sp, err := tx.Begin(ctx)
			if err != nil {
				return err
			}
			staged, err := StageDecisionNotices(ctx, sp, cfg, d)
			if err != nil {
				_ = sp.Rollback(ctx)
				// Lời nhắn hỏng không được làm hỏng quyết định: đọc lại phiếu như Python refresh().
				fresh, rerr := store.ScanTicket(tx.QueryRow(ctx, "SELECT "+store.TicketColumns+" FROM tickets WHERE id = $1", d.ID))
				if rerr == nil && fresh != nil {
					*d = *fresh
				}
				continue
			}
			if err := sp.Commit(ctx); err != nil {
				return err
			}
			notices = append(notices, staged...)
		}
		out = Serialize(t)
		return DropStaleCandidates(ctx, tx, []map[string]any{out})
	})
	if err != nil {
		return nil, nil, err
	}
	verb := "đã từ chối"
	if decision == "approved" {
		verb = "đã duyệt"
	}
	uniq := map[string]bool{}
	for _, n := range notices {
		uniq[n.SessionID] = true
	}
	return map[string]any{"ok": true, "approval": out, "order_updated": orderUpdated,
		"message": fmt.Sprintf("Chủ shop %s yêu cầu %s.", verb, code), "customer_notified_sessions": len(uniq)}, notices, nil
}

func restoreStockOnce(ctx context.Context, tx pgx.Tx, t *store.Ticket, o *store.Order) error {
	var prior int64
	err := tx.QueryRow(ctx, `SELECT id FROM tickets WHERE kind = 'approval' AND order_code = $1 AND status = 'approved'
		AND id != $2 AND payload->>'approval_kind' = 'refund_exception' LIMIT 1`, o.OrderCode, t.ID).Scan(&prior)
	if err == nil {
		return nil
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return err
	}
	restore := map[string]int64{}
	for _, it := range listOf(store.DecodeAny(o.Items)) {
		m, ok := it.(map[string]any)
		if !ok {
			continue
		}
		sku := strings.ToUpper(business.PyStrip(business.PyStr(valueOr(m["sku"], ""))))
		qty, ok := business.StrictInt(m["qty"])
		if sku != "" && ok && qty > 0 {
			restore[sku] += qty
		}
	}
	if len(restore) == 0 {
		return nil
	}
	skus := make([]string, 0, len(restore))
	for k := range restore {
		skus = append(skus, k)
	}
	sort.Strings(skus)
	locked, err := store.CollectProducts(tx.Query(ctx, "SELECT "+store.ProductColumns+" FROM products WHERE sku = ANY($1) ORDER BY sku FOR UPDATE", skus))
	if err != nil {
		return err
	}
	for _, p := range locked {
		if _, err := tx.Exec(ctx, "UPDATE products SET stock = stock + $2 WHERE sku = $1", p.SKU, restore[p.SKU]); err != nil {
			return err
		}
	}
	return nil
}

// WebhookDecided port POST /api/webhooks/approval-decided (sau khi đã kiểm khóa API).
func WebhookDecided(ctx context.Context, pool store.TxStarter, cfg sessions.Settings, rawCode string, decision *string, in *DecisionInput) (map[string]any, error) {
	code := business.NormalizeApprovalCode(rawCode)
	if code == "" {
		return nil, httpErr(400, "Mã yêu cầu duyệt phải có dạng AP-xxxx.")
	}
	if decision != nil {
		res, _, err := Decide(ctx, pool, cfg, code, *decision, in)
		var he *HTTPError
		if err == nil {
			return map[string]any{"ok": true, "code": code, "status": res["approval"].(map[string]any)["status"],
				"order_updated": res["order_updated"], "already_notified": false, "notified_sessions": res["customer_notified_sessions"]}, nil
		}
		if !errors.As(err, &he) || he.Status != 409 {
			return nil, err
		}
	}
	var status string
	var already bool
	var notices []Notice
	err := pgx.BeginFunc(ctx, pool, func(tx pgx.Tx) error {
		t, err := store.ScanTicket(tx.QueryRow(ctx, "SELECT "+store.TicketColumns+" FROM tickets WHERE code = $1 AND kind = 'approval' FOR UPDATE", code))
		if err != nil {
			return err
		}
		if t == nil {
			return httpErr(404, "Không tìm thấy yêu cầu %s.", code)
		}
		if t.Status != "approved" && t.Status != "rejected" {
			return httpErr(409, "Yêu cầu %s chưa được Chủ shop quyết định (%s).", code, t.Status)
		}
		if decision != nil && t.Status != *decision {
			return httpErr(409, "Yêu cầu %s đã được xử lý trước đó (%s).", code, t.Status)
		}
		already = store.Truthy(t.Payload[NotifiedKey])
		if !already {
			if notices, err = StageDecisionNotices(ctx, tx, cfg, t); err != nil {
				return err
			}
		}
		status = t.Status
		return nil
	})
	if err != nil {
		return nil, err
	}
	uniq := map[string]bool{}
	for _, n := range notices {
		uniq[n.SessionID] = true
	}
	return map[string]any{"ok": true, "code": code, "status": status, "order_updated": false,
		"already_notified": already, "notified_sessions": len(uniq)}, nil
}
