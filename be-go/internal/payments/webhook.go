// Package payments port be/app/services/payment_webhook_core.py và receipt_core.py: đối soát
// tiền vào từ ngân hàng và biên lai OCR. Thứ tự khóa: advisory(order) → Ticket (id tăng) → Order.
package payments

import (
	"context"
	"fmt"
	"regexp"
	"strconv"
	"strings"
	"time"
	"unicode"

	"github.com/jackc/pgx/v5"
	"golang.org/x/text/unicode/norm"

	"techdesk.local/be-go/internal/business"
	"techdesk.local/be-go/internal/store"
)

const (
	UnmatchedTransferKey = "unmatched_transfer"
	unmatchedContentMax  = 160
	candidateScanLimit   = 50
	candidateOrderLimit  = 5
	candidateOrderWindow = "48 hours"
	maxTxRefLen          = 128
)

// Bỏ lookbehind/lookahead của Python; kiểm thủ công trong ExtractOrderCode.
var transferOrderCodeRE = regexp.MustCompile(`(?:DH|dh|Dh|dH)(?:-\s*0*(\d{1,8})|[\s_]+0*(\d{3,8})|0*(\d{3,8}))`)

func isASCIIAlnum(b byte) bool {
	return (b >= 'A' && b <= 'Z') || (b >= 'a' && b <= 'z') || (b >= '0' && b <= '9')
}

// ExtractOrderCode trích DH-xxxx từ nội dung chuyển khoản (ưu tiên code_hint).
func ExtractOrderCode(content, codeHint string) string {
	for _, cand := range []string{codeHint, content} {
		if business.PyStrip(cand) == "" {
			continue
		}
		s := norm.NFKC.String(cand)
		for off := 0; off < len(s); {
			loc := transferOrderCodeRE.FindStringSubmatchIndex(s[off:])
			if loc == nil {
				break
			}
			start, end := off+loc[0], off+loc[1]
			okBefore := start == 0 || !isASCIIAlnum(s[start-1])
			nextR := rune(0)
			if end < len(s) {
				nextR = []rune(s[end:])[0]
			}
			if okBefore && !unicode.IsDigit(nextR) {
				for g := 1; g <= 3; g++ {
					if loc[2*g] >= 0 {
						n, _ := strconv.ParseInt(s[off+loc[2*g]:off+loc[2*g+1]], 10, 64)
						if n > 0 {
							return business.FormatCode("DH", n)
						}
						break
					}
				}
			}
			off = start + 1
		}
	}
	return ""
}

func nowISO() string { return business.PyISOTime(time.Now()) }

// fmtVND định dạng "1.590.000₫".
func fmtVND(n int64) string { return business.FormatVND(n) + "₫" }

// fmtComma định dạng "1,590,000₫" (giữ nguyên chỗ Python không đổi dấu phẩy).
func fmtComma(n int64) string { return strings.ReplaceAll(business.FormatVND(n), ".", ",") + "₫" }

func payloadBool(t *store.Ticket, key string) bool { return store.Truthy(t.Payload[key]) }

// UpsertPaymentApprovalTicket port _upsert_payment_approval_ticket_row.
func UpsertPaymentApprovalTicket(ctx context.Context, tx pgx.Tx, locked []*store.Ticket, orderCode, kind, summary string,
	excess bool, extra map[string]any) (*store.Ticket, string, error) {
	comment := map[string]any{"text": summary, "created_at": nowISO()}
	for i := len(locked) - 1; i >= 0; i-- {
		t := locked[i]
		if t.Payload["approval_kind"] == kind && payloadBool(t, "excess_transfer") == excess {
			t.Comments = append(t.Comments, comment)
			t.Priority = "high"
			for k, v := range extra {
				t.Payload[k] = v
			}
			return t, "updated", store.SaveTicket(ctx, tx, t)
		}
	}
	payload := map[string]any{"approval_kind": kind, "requested_discount_pct": nil}
	if excess {
		payload["excess_transfer"] = true
	}
	for k, v := range extra {
		payload[k] = v
	}
	oc := orderCode
	t := &store.Ticket{Kind: "approval", OrderCode: &oc, Status: "pending", Priority: "high", Summary: summary,
		Payload: payload, Comments: []any{comment}}
	if err := store.InsertTicket(ctx, tx, t, "AP"); err != nil {
		return nil, "", err
	}
	return t, "created", nil
}

// IsOpenCustomerClaim: phiếu "khách báo đã chuyển" đang mở.
func IsOpenCustomerClaim(t *store.Ticket) bool {
	return t.Payload["approval_kind"] == "receipt_review" && !payloadBool(t, "excess_transfer") &&
		!payloadBool(t, UnmatchedTransferKey)
}

func suggestOrdersForUnmatched(ctx context.Context, tx pgx.Tx, amount int64) ([]any, []*store.Ticket, error) {
	orders, err := store.CollectOrders(tx.Query(ctx, "SELECT "+store.OrderColumns+` FROM orders
		WHERE total = $1 AND payment_status = 'pending' AND order_status = 'created' AND payment_method != 'cod'
		AND created_at >= now() - interval '`+candidateOrderWindow+`'
		ORDER BY created_at DESC LIMIT $2`, amount, candidateOrderLimit))
	if err != nil || len(orders) == 0 {
		return []any{}, nil, err
	}
	codes := make([]string, len(orders))
	for i, o := range orders {
		codes[i] = o.OrderCode
	}
	tickets, err := store.CollectTickets(tx.Query(ctx, "SELECT "+store.TicketColumns+` FROM tickets
		WHERE kind = 'approval' AND status IN ('pending', 'open') AND order_code = ANY($1)
		ORDER BY id ASC FOR UPDATE`, codes))
	if err != nil {
		return nil, nil, err
	}
	claimByOrder := map[string]*store.Ticket{}
	var claimOrder []string
	for _, t := range tickets {
		if !IsOpenCustomerClaim(t) || t.OrderCode == nil {
			continue
		}
		if _, ok := claimByOrder[*t.OrderCode]; !ok {
			claimByOrder[*t.OrderCode] = t
			claimOrder = append(claimOrder, *t.OrderCode)
		}
	}
	suggestions := make([]any, 0, len(orders))
	for _, o := range orders {
		var claimCode any
		if c, ok := claimByOrder[o.OrderCode]; ok {
			claimCode = c.Code
		}
		var created any
		if o.CreatedAt != nil {
			created = store.PyISO(*o.CreatedAt)
		}
		suggestions = append(suggestions, map[string]any{
			"order_code": o.OrderCode, "total": o.Total, "created_at": created, "claim_code": claimCode,
		})
	}
	claims := make([]*store.Ticket, 0, len(claimOrder))
	for _, code := range claimOrder {
		claims = append(claims, claimByOrder[code])
	}
	return suggestions, claims, nil
}

func createUnmatchedTransferTicket(ctx context.Context, tx pgx.Tx, txRef string, amount int64, content, parsedCode string) (string, error) {
	shown := business.TruncateRunes(content, unmatchedContentMax)
	codeNote := ""
	if parsedCode != "" {
		codeNote = fmt.Sprintf(" (mã %s không tồn tại)", parsedCode)
	}
	candidates, claims, err := suggestOrdersForUnmatched(ctx, tx, amount)
	if err != nil {
		return "", err
	}
	suggestion := " Chưa thấy đơn đang chờ nào cùng số tiền trong 48 giờ qua."
	if len(candidates) > 0 {
		var hints []string
		for _, c := range candidates {
			m := c.(map[string]any)
			if m["claim_code"] != nil {
				hints = append(hints, fmt.Sprintf("%s (khách đã báo chuyển, %s)", m["order_code"], m["claim_code"]))
			} else {
				hints = append(hints, m["order_code"].(string))
			}
		}
		suggestion = " Đơn đang chờ cùng số tiền: " + strings.Join(hints, ", ") + "."
	}
	summary := fmt.Sprintf("Ngân hàng báo có %s (mã GD %s) nhưng nội dung chuyển khoản \"%s\" không khớp đơn hàng nào%s. "+
		"Cần chủ shop đối chiếu, gán vào đúng đơn (assign_order_code) hoặc hoàn tiền cho khách.%s",
		fmtVND(amount), txRef, shown, codeNote, suggestion)
	now := nowISO()
	t := &store.Ticket{Kind: "approval", Status: "pending", Priority: "high", Summary: summary,
		Payload: map[string]any{
			"approval_kind": "receipt_review", "requested_discount_pct": nil, UnmatchedTransferKey: true,
			"transfer":         map[string]any{"tx_ref": txRef, "amount": amount, "content": shown, "received_at": now},
			"candidate_orders": candidates,
		},
		Comments: []any{map[string]any{"text": summary, "created_at": now}},
	}
	if err := store.InsertTicket(ctx, tx, t, "AP"); err != nil {
		return "", err
	}
	candidate := map[string]any{"approval_code": t.Code, "tx_ref": txRef, "amount": amount, "received_at": now}
	for _, claim := range claims {
		existing, _ := claim.Payload["candidate_transfers"].([]any)
		dup := false
		for _, c := range existing {
			if m, ok := c.(map[string]any); ok && m["tx_ref"] == txRef {
				dup = true
			}
		}
		if dup {
			continue
		}
		claim.Payload["candidate_transfers"] = append(append([]any{}, existing...), candidate)
		claim.Comments = append(claim.Comments, map[string]any{
			"text": fmt.Sprintf("Có khoản %s chưa khớp nội dung vừa về (mã GD %s, %s); chủ shop đối chiếu rồi gán vào đơn này.",
				fmtVND(amount), txRef, t.Code),
			"created_at": now,
		})
		if err := store.SaveTicket(ctx, tx, claim); err != nil {
			return "", err
		}
	}
	return t.Code, nil
}

// ListUnmatchedTransferCandidates port list_unmatched_transfer_candidates.
func ListUnmatchedTransferCandidates(ctx context.Context, db store.Querier, amount int64, limit int) ([]any, error) {
	rows, err := store.CollectTickets(db.Query(ctx, "SELECT "+store.TicketColumns+` FROM tickets
		WHERE kind = 'approval' AND status IN ('pending', 'open') AND order_code IS NULL
		ORDER BY id DESC LIMIT $1`, candidateScanLimit))
	if err != nil {
		return nil, err
	}
	out := []any{}
	for _, t := range rows {
		transfer, _ := t.Payload["transfer"].(map[string]any)
		amt, ok := store.JSONInt(transfer["amount"])
		if !payloadBool(t, UnmatchedTransferKey) || !ok || amt != amount {
			continue
		}
		out = append(out, map[string]any{"approval_code": t.Code, "tx_ref": transfer["tx_ref"], "amount": amount,
			"received_at": transfer["received_at"]})
		if len(out) >= limit {
			break
		}
	}
	return out, nil
}

// TransferError là lỗi đầu vào của webhook (ValueError ở Python).
type TransferError struct{ Code string }

func (e *TransferError) Error() string { return e.Code }

// ReconcileIncomingTransfer port reconcile_incoming_transfer_in_session.
func ReconcileIncomingTransfer(ctx context.Context, db store.TxStarter, txRef string, amount int64, content, codeHint string) (map[string]any, error) {
	cleanRef := business.TruncateRunes(business.PyStrip(txRef), maxTxRefLen)
	if cleanRef == "" {
		return nil, &TransferError{"MISSING_TX_REF"}
	}
	if amount <= 0 {
		return nil, &TransferError{"NON_POSITIVE_TRANSFER_AMOUNT"}
	}
	cleanContent := business.PyStrip(content)
	parsed := ExtractOrderCode(cleanContent, codeHint)

	var result map[string]any
	var riskStatus, approvalCode, matched string
	err := pgx.BeginFunc(ctx, db, func(tx pgx.Tx) error {
		var locked []*store.Ticket
		var order *store.Order
		var err error
		if parsed != "" {
			if err = store.AdvisoryLockOrderPayment(ctx, tx, parsed); err != nil {
				return err
			}
			if locked, err = store.LockAwaitingApprovalTickets(ctx, tx, parsed); err != nil {
				return err
			}
			if order, err = store.LockOrderByCode(ctx, tx, parsed); err != nil {
				return err
			}
		}
		effective := parsed
		if order != nil {
			effective = order.OrderCode
		} else if effective == "" {
			effective = "UNMATCHED"
		}
		riskStatus = "valid"
		riskReason := ""
		if order == nil {
			riskStatus = "unmatched"
			riskReason = "Không tìm thấy đơn hàng khớp mã trong nội dung chuyển khoản."
		} else if order.OrderStatus == "refund_approved" || order.OrderStatus == "cancelled" {
			riskStatus = "refund_needed"
			riskReason = fmt.Sprintf("Đơn %s đã ở trạng thái %s nhưng phát sinh giao dịch chuyển khoản mới.", order.OrderCode, order.OrderStatus)
		} else if order.PaymentStatus == "paid" {
			riskStatus = "overpaid"
			riskReason = fmt.Sprintf("Đơn %s đã thanh toán trước đó, nhận thêm %s.", order.OrderCode, fmtComma(amount))
		} else if amount != order.Total {
			riskStatus = "amount_mismatch"
			riskReason = fmt.Sprintf("Số tiền nhận (%s) lệch với tổng đơn (%s).", fmtComma(amount), fmtComma(order.Total))
		}
		inserted, err := store.InsertReceiptIfNew(ctx, tx, store.Receipt{OrderCode: effective, TxRef: cleanRef, Amount: amount,
			Content: cleanContent, RiskStatus: riskStatus, RiskReason: riskReason})
		if err != nil {
			return err
		}
		if !inserted {
			var oc, ps, os any
			oc = nilIfEmpty(parsed)
			if order != nil {
				oc, ps, os = order.OrderCode, order.PaymentStatus, order.OrderStatus
			}
			result = map[string]any{"ok": true, "duplicate": true, "tx_ref": cleanRef, "order_code": oc,
				"order_updated": false, "payment_status": ps, "order_status": os, "risk_status": "duplicate",
				"approval_code": nil, "message": fmt.Sprintf("Giao dịch %s đã được xử lý trước đó.", cleanRef)}
			return nil
		}
		orderUpdated := false
		if order == nil {
			if approvalCode, err = createUnmatchedTransferTicket(ctx, tx, cleanRef, amount, cleanContent, parsed); err != nil {
				return err
			}
		} else {
			switch riskStatus {
			case "valid":
				prior := order.PaymentStatus
				order.PaymentStatus = "paid"
				if order.OrderStatus == "created" {
					order.OrderStatus = "confirmed"
				}
				orderUpdated = true
				var reviews []*store.Ticket
				hasNonWebhook := false
				for _, t := range locked {
					if t.Payload["approval_kind"] == "receipt_review" && !payloadBool(t, "excess_transfer") {
						reviews = append(reviews, t)
						if !payloadBool(t, "awaiting_bank_webhook") {
							hasNonWebhook = true
						}
					}
				}
				now := nowISO()
				for _, t := range reviews {
					if prior == "review_required" && hasNonWebhook {
						t.Comments = append(t.Comments, map[string]any{"text": fmt.Sprintf(
							"Đơn đã nhận thêm giao dịch đủ tiền (%s) và chuyển sang paid; giữ phiếu mở để kiểm tra khoản chuyển trước.", cleanRef),
							"created_at": now})
						approvalCode = t.Code
					} else {
						t.Status = "approved"
						t.Payload["reviewer_note"] = fmt.Sprintf("Tự động xác nhận từ ngân hàng (%s)", cleanRef)
						t.Payload["reviewed_at"] = now
						t.Comments = append(t.Comments, map[string]any{"text": fmt.Sprintf("Hệ thống tự động gạch nợ đủ tiền (%s).", cleanRef), "created_at": now})
					}
					if err := store.SaveTicket(ctx, tx, t); err != nil {
						return err
					}
				}
			case "amount_mismatch":
				order.PaymentStatus = "review_required"
				orderUpdated = true
				t, _, err := UpsertPaymentApprovalTicket(ctx, tx, locked, order.OrderCode, "receipt_review", fmt.Sprintf(
					"Ngân hàng báo có %s (mã GD %s) lệch với tổng đơn %s (%s). Cần chủ shop kiểm tra.",
					fmtVND(amount), cleanRef, order.OrderCode, fmtVND(order.Total)), false, nil)
				if err != nil {
					return err
				}
				approvalCode = t.Code
			case "overpaid":
				t, _, err := UpsertPaymentApprovalTicket(ctx, tx, locked, order.OrderCode, "receipt_review", fmt.Sprintf(
					"Đơn %s đã thanh toán nhưng nhận thêm %s (mã GD %s). Cần kiểm tra hoàn khoản chuyển dư.",
					order.OrderCode, fmtVND(amount), cleanRef), true, nil)
				if err != nil {
					return err
				}
				approvalCode = t.Code
			case "refund_needed":
				t, _, err := UpsertPaymentApprovalTicket(ctx, tx, locked, order.OrderCode, "receipt_review", fmt.Sprintf(
					"Đơn %s đã hủy/hoàn nhưng khách chuyển khoản %s (mã GD %s). Cần hoàn tiền lại cho khách.",
					order.OrderCode, fmtVND(amount), cleanRef), true, nil)
				if err != nil {
					return err
				}
				approvalCode = t.Code
			}
			if err := store.SaveOrderStatus(ctx, tx, order); err != nil {
				return err
			}
		}
		var ps, os any
		matched = parsed
		if order != nil {
			ps, os, matched = order.PaymentStatus, order.OrderStatus, order.OrderCode
		}
		result = map[string]any{"ok": true, "duplicate": false, "tx_ref": cleanRef, "order_code": nilIfEmpty(matched),
			"order_updated": orderUpdated, "payment_status": ps, "order_status": os, "risk_status": riskStatus,
			"approval_code": nilIfEmpty(approvalCode)}
		return nil
	})
	if err != nil {
		return nil, err
	}
	if result["duplicate"] == true {
		return result, nil
	}
	switch {
	case riskStatus == "valid" && matched != "":
		result["message"] = fmt.Sprintf("Đã xác nhận thanh toán đơn %s và chuyển sang chuẩn bị giao hàng.", matched)
	case riskStatus == "unmatched":
		result["message"] = fmt.Sprintf("Đã ghi nhận biến động số dư nhưng chưa khớp mã đơn DH-xxxx; đã tạo %s để chủ shop đối chiếu.", approvalCode)
	default:
		result["message"] = fmt.Sprintf("Đã ghi nhận giao dịch %s ở trạng thái %s.", cleanRef, riskStatus)
	}
	return result, nil
}

func nilIfEmpty(s string) any {
	if s == "" {
		return nil
	}
	return s
}
