// Package approvals port be/app/api/approvals.py và be/app/services/approval_notify.py: chủ shop
// duyệt/từ chối phiếu AP-xxxx, cập nhật đơn/tồn kho nguyên tử và nhắn khách chủ động.
package approvals

import (
	"context"
	"encoding/json"
	"fmt"
	"sort"
	"time"

	"github.com/jackc/pgx/v5"

	"techdesk.local/be-go/internal/business"
	"techdesk.local/be-go/internal/sessions"
	"techdesk.local/be-go/internal/store"
)

const (
	NotifiedKey    = "customer_notified_at"
	ProactiveEvent = "approval_decided"
)

var (
	payableMethods = map[string]bool{"vietqr": true, "installment": true}
	closedOrder    = map[string]bool{"refund_approved": true, "cancelled": true}
)

// Notice là lời nhắn chủ động đã ghi vào một phiên chat.
type Notice struct {
	SessionID, Text, TurnID string
	Grounding               map[string]any
}

func vnd(n int64) string { return business.FormatVND(n) + "₫" }

func kindOf(t *store.Ticket) string {
	if v := t.Payload["approval_kind"]; store.Truthy(v) {
		return business.PyStr(v)
	}
	return "b2b_discount"
}

func intOrNil(v any) any {
	if n, ok := business.StrictInt(v); ok {
		return n
	}
	return nil
}

func approvalArtifact(t *store.Ticket, customerMessage string) map[string]any {
	var oc any
	if t.OrderCode != nil {
		oc = *t.OrderCode
	}
	return map[string]any{"type": "approval", "action": "decided", "code": t.Code, "approval_kind": kindOf(t),
		"order_code": oc, "status": t.Status, "priority": t.Priority, "summary": t.Summary,
		"requested_discount_pct": t.Payload["requested_discount_pct"],
		"approved_discount_pct":  intOrNil(t.Payload["approved_discount_pct"]), "customer_message": customerMessage}
}

func orderArtifact(o *store.Order) map[string]any {
	items := store.DecodeAny(o.Items)
	if items == nil {
		items = []any{}
	}
	return map[string]any{"type": "order", "order_code": o.OrderCode, "order_status": o.OrderStatus,
		"payment_status": o.PaymentStatus, "payment_method": o.PaymentMethod, "installment_months": o.InstallmentMonths,
		"subtotal": o.Subtotal, "discount": o.Discount, "total": o.Total, "items": items}
}

// BuildGrounding trích mã, SKU và số tiền trong artifacts cho Guardrails.
func BuildGrounding(artifacts []map[string]any) map[string]any {
	codes, skus, amounts := []any{}, []any{}, []any{}
	isInt := func(v any) (int64, bool) {
		switch x := v.(type) {
		case int64:
			return x, true
		case int:
			return int64(x), true
		}
		return business.StrictInt(v)
	}
	for _, art := range artifacts {
		for _, k := range []string{"code", "order_code", "approval_code"} {
			if s, ok := art[k].(string); ok && s != "" {
				codes = append(codes, s)
			}
		}
		for _, k := range []string{"subtotal", "discount", "total", "amount"} {
			if n, ok := isInt(art[k]); ok {
				amounts = append(amounts, n)
			}
		}
		lines := linesOf(art["lines"])
		if len(lines) == 0 {
			lines = linesOf(art["items"])
		}
		for _, l := range lines {
			if s, ok := l["sku"].(string); ok && s != "" {
				skus = append(skus, s)
			}
			for _, k := range []string{"unit_price", "line_total"} {
				if n, ok := isInt(l[k]); ok {
					amounts = append(amounts, n)
				}
			}
		}
	}
	return map[string]any{"codes": codes, "skus": skus, "amounts": amounts}
}

// linesOf chuẩn hóa danh sách dòng ([]any, []map, []QuoteLine) thành []map.
func linesOf(v any) []map[string]any {
	if v == nil {
		return nil
	}
	raw, err := json.Marshal(v)
	if err != nil {
		return nil
	}
	var list []any
	if json.Unmarshal(raw, &list) != nil {
		return nil
	}
	var out []map[string]any
	for _, it := range list {
		if m, ok := it.(map[string]any); ok {
			// float64 → int64 cho số nguyên.
			for k, val := range m {
				if f, ok := val.(float64); ok && f == float64(int64(f)) {
					m[k] = int64(f)
				}
			}
			out = append(out, m)
		}
	}
	return out
}

// ComposeDecisionMessage port compose_decision_message (hàm thuần).
func ComposeDecisionMessage(t *store.Ticket, order *store.Order, orderVerified bool, draftQuote map[string]any,
	qr map[string]any) (string, []map[string]any) {
	kind := kindOf(t)
	code := t.Code
	approved := t.Status == "approved"
	pct, pctInt := business.StrictInt(t.Payload["approved_discount_pct"])
	requested, reqInt := business.StrictInt(t.Payload["requested_discount_pct"])
	orderCode := "None"
	if order != nil {
		orderCode = order.OrderCode
	} else if t.OrderCode != nil {
		orderCode = *t.OrderCode
	}
	var extra []map[string]any
	var text, card string
	draftOK := draftQuote != nil && !store.Truthy(draftQuote["warnings"])
	switch {
	case kind == "b2b_discount" && approved:
		pctText := "yêu cầu chiết khấu"
		if pctInt {
			pctText = fmt.Sprintf("chiết khấu %d%%", pct)
		}
		card = fmt.Sprintf("Chủ shop đã duyệt %s.", pctText)
		switch {
		case order != nil && order.PaymentStatus == "pending" && !closedOrder[order.OrderStatus]:
			if !orderVerified {
				text = fmt.Sprintf("Dạ em báo tin vui: chủ shop đã duyệt %s cho đơn %s (phiếu %s) ạ. Anh/chị nhắn giúp em số điện thoại đặt đơn %s "+
					"để em xác thực và gửi lại thông tin đơn theo giá mới nhé.", pctText, orderCode, code, orderCode)
				card += " Nhắn số điện thoại đặt đơn để xem thông tin theo giá mới."
			} else {
				text = fmt.Sprintf("Dạ em báo tin vui: chủ shop đã duyệt %s cho đơn %s (phiếu %s) ạ. Tổng thanh toán mới của đơn là %s (đã giảm %s).",
					pctText, orderCode, code, vnd(order.Total), vnd(order.Discount))
				extra = append(extra, orderArtifact(order))
				switch {
				case qr != nil && store.Truthy(qr["is_demo"]):
					text += " " + business.DemoTransferNotice
				case qr != nil && store.Truthy(qr["url"]):
					text += " Mã VietQR bên dưới đã cập nhật đúng số tiền mới, anh/chị quét giúp em nhé."
					card += " Bạn có thể thanh toán qua VietQR bên dưới."
				case order.PaymentMethod == "cod":
					text += " Anh/chị thanh toán theo tổng mới này khi nhận hàng giúp em nhé."
				default:
					text += " " + business.TransferUnavailable
				}
				if qr != nil {
					extra = append(extra, qr)
				}
			}
		case order != nil:
			text = fmt.Sprintf("Dạ chủ shop đã duyệt %s cho phiếu %s ạ. Tuy nhiên đơn %s đã được thanh toán hoặc đã đóng trước đó nên không đổi giá lại được. "+
				"Anh/chị nhắn em nếu muốn lên giỏ hàng mới để em báo giá nhé.", pctText, code, orderCode)
		case draftOK:
			total, _ := store.JSONInt(draftQuote["total"])
			disc, _ := store.JSONInt(draftQuote["discount"])
			text = fmt.Sprintf("Dạ em báo tin vui: chủ shop đã duyệt %s cho yêu cầu %s ạ. Giỏ hàng của anh/chị sau ưu đãi còn %s (đã giảm %s). "+
				"Anh/chị nhắn \"chốt đơn\" kèm thông tin nhận hàng để em lên đơn theo giá đã duyệt nhé.", pctText, code, vnd(total), vnd(disc))
			card += " Bạn có thể nhắn \"chốt đơn\" để đặt hàng theo giá đã duyệt."
			q := copyMap(draftQuote)
			q["approval_code"] = code
			q["approved_discount_pct"] = intOrNil(t.Payload["approved_discount_pct"])
			extra = append(extra, q)
		default:
			text = fmt.Sprintf("Dạ chủ shop đã duyệt %s cho yêu cầu %s ạ. Giỏ hàng vừa có thay đổi về tồn kho, "+
				"anh/chị nhắn em để em kiểm tra và báo giá lại theo mức mới nhé.", pctText, code)
		}
	case kind == "b2b_discount":
		reqText := "mức chiết khấu"
		if reqInt {
			reqText = fmt.Sprintf("mức chiết khấu %d%%", requested)
		}
		card = "Chủ shop đã từ chối yêu cầu này."
		text = fmt.Sprintf("Dạ rất tiếc, chủ shop chưa thể duyệt %s cho yêu cầu %s ạ.", reqText, code)
		if draftOK {
			total, _ := store.JSONInt(draftQuote["total"])
			disc, _ := store.JSONInt(draftQuote["discount"])
			if store.Truthy(draftQuote["discount"]) {
				text += fmt.Sprintf(" Giỏ hàng vẫn được giữ ưu đãi sỉ tự động, tổng hiện tại là %s (đã giảm %s).", vnd(total), vnd(disc))
			} else {
				text += fmt.Sprintf(" Tổng giỏ hàng theo giá niêm yết là %s.", vnd(total))
			}
			extra = append(extra, draftQuote)
		}
		text += " Anh/chị muốn em chốt đơn theo giá này hay điều chỉnh giỏ hàng không ạ?"
	case kind == "receipt_review" && approved:
		switch {
		case store.Truthy(t.Payload["excess_transfer"]):
			card = "Chủ shop đã xử lý phiếu rà soát khoản chuyển cần hoàn."
			text = fmt.Sprintf("Dạ chủ shop đã xử lý phiếu rà soát khoản chuyển cần hoàn %s cho đơn %s ạ. Trạng thái đơn được giữ nguyên.", code, orderCode)
		case order != nil && order.PaymentStatus == "paid" && !closedOrder[order.OrderStatus]:
			card = "Chủ shop đã xác nhận thanh toán."
			text = fmt.Sprintf("Dạ chủ shop đã đối chiếu và xác nhận thanh toán cho đơn %s (phiếu %s) ạ.", orderCode, code)
		default:
			card = "Chủ shop đã xử lý phiếu rà soát giao dịch."
			text = fmt.Sprintf("Dạ chủ shop đã xử lý phiếu rà soát %s cho đơn %s ạ.", code, orderCode)
		}
		if order != nil && orderVerified {
			extra = append(extra, orderArtifact(order))
		}
	case kind == "receipt_review":
		if store.Truthy(t.Payload["excess_transfer"]) {
			card = "Chủ shop chưa duyệt phiếu rà soát khoản chuyển cần hoàn."
			text = fmt.Sprintf("Dạ %s Phiếu %s của đơn %s ạ.", card, code, orderCode)
		} else {
			card = "Chủ shop chưa xác nhận được giao dịch này."
			text = fmt.Sprintf("Dạ chủ shop chưa đối chiếu được khoản chuyển khoản cho đơn %s (phiếu %s) ạ. Anh/chị kiểm tra lại giúp em số tiền và nội dung chuyển khoản có đúng "+
				"mã đơn không, hoặc gửi ảnh biên lai rõ hơn để em hỗ trợ tiếp nhé.", orderCode, code)
		}
	case approved:
		card = "Chủ shop đã chấp thuận yêu cầu đổi trả/hoàn tiền."
		text = fmt.Sprintf("Dạ chủ shop đã chấp thuận yêu cầu đổi trả/hoàn tiền cho đơn %s (phiếu %s) ạ. Bộ phận chăm sóc khách hàng sẽ liên hệ anh/chị để hướng dẫn gửi hàng "+
			"và hoàn tiền.", orderCode, code)
	default:
		card = "Chủ shop đã từ chối yêu cầu này."
		text = fmt.Sprintf("Dạ em rất tiếc, chủ shop chưa thể chấp thuận yêu cầu đổi trả/hoàn tiền ngoài chính sách cho đơn %s (phiếu %s) ạ. "+
			"Nếu sản phẩm đang gặp lỗi, em có thể hỗ trợ mở phiếu bảo hành cho anh/chị ngay.", orderCode, code)
	}
	return text, append([]map[string]any{approvalArtifact(t, card)}, extra...)
}

func copyMap(m map[string]any) map[string]any {
	out := make(map[string]any, len(m))
	for k, v := range m {
		out[k] = v
	}
	return out
}

func sessionsShowingTicket(ctx context.Context, tx pgx.Tx, t *store.Ticket) ([]string, error) {
	ids := map[string]bool{}
	for _, k := range []string{"chat_session_id", "draft_session_id"} {
		if s, ok := t.Payload[k].(string); ok && s != "" {
			ids[s] = true
		}
	}
	idList := sortedKeys(ids)
	probe, _ := json.Marshal([]map[string]string{{"type": "approval", "code": t.Code}})
	rows, err := tx.Query(ctx, `SELECT DISTINCT session_id FROM chat_messages WHERE role = 'assistant'
		AND ((trace->'artifacts') @> $1::jsonb OR session_id = ANY($2))`, string(probe), idList)
	if err != nil {
		return nil, err
	}
	found := map[string]bool{}
	for rows.Next() {
		var sid string
		if err := rows.Scan(&sid); err != nil {
			rows.Close()
			return nil, err
		}
		found[sid] = true
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return nil, err
	}
	rows.Close()
	var missing []string
	for id := range ids {
		if !found[id] {
			missing = append(missing, id)
		}
	}
	if len(missing) > 0 {
		rows, err := tx.Query(ctx, "SELECT id FROM chat_sessions WHERE id = ANY($1)", missing)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var sid string
			if err := rows.Scan(&sid); err != nil {
				rows.Close()
				return nil, err
			}
			found[sid] = true
		}
		if err := rows.Err(); err != nil {
			rows.Close()
			return nil, err
		}
		rows.Close()
	}
	return sortedKeys(found), nil
}

func sortedKeys(m map[string]bool) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

// TraceVerifiesOrder port _trace_verifies_order.
func TraceVerifiesOrder(trace map[string]any, orderCode string) bool {
	for _, a := range listOf(trace["artifacts"]) {
		art, ok := a.(map[string]any)
		if !ok || art["order_code"] != orderCode {
			continue
		}
		if art["type"] == "qr" || art["type"] == "vietqr" {
			return true
		}
		if _, ok := art["items_warranty"].([]any); ok && art["type"] == "order" {
			return true
		}
	}
	for _, c := range listOf(trace["tool_calls"]) {
		tc, ok := c.(map[string]any)
		if ok && tc["name"] == "create_order_with_qr" && tc["ok"] == true {
			if s := business.PyStr(valueOr(tc["summary"], "")); len(s) >= len("Đơn "+orderCode) && s[:len("Đơn "+orderCode)] == "Đơn "+orderCode {
				return true
			}
		}
	}
	return false
}

func valueOr(v, def any) any {
	if v == nil {
		return def
	}
	return v
}

func listOf(v any) []any {
	l, _ := v.([]any)
	return l
}

func verifiedSessionsForOrder(ctx context.Context, tx pgx.Tx, sessionIDs []string, o *store.Order) (map[string]bool, error) {
	verified := map[string]bool{}
	if len(sessionIDs) == 0 || o.OrderCode == "" {
		return verified, nil
	}
	if o.CustomerID != nil {
		rows, err := tx.Query(ctx, "SELECT id FROM chat_sessions WHERE id = ANY($1) AND customer_id = $2", sessionIDs, *o.CustomerID)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var sid string
			if err := rows.Scan(&sid); err != nil {
				rows.Close()
				return nil, err
			}
			if sid != "" {
				verified[sid] = true
			}
		}
		if err := rows.Err(); err != nil {
			rows.Close()
			return nil, err
		}
		rows.Close()
	}
	var remaining []string
	for _, sid := range sessionIDs {
		if !verified[sid] {
			remaining = append(remaining, sid)
		}
	}
	if len(remaining) > 0 {
		rows, err := tx.Query(ctx, "SELECT session_id, trace FROM chat_messages WHERE session_id = ANY($1) AND role = 'assistant'", remaining)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var sid string
			var trace []byte
			if err := rows.Scan(&sid, &trace); err != nil {
				rows.Close()
				return nil, err
			}
			if TraceVerifiesOrder(store.DecodeObject(trace), o.OrderCode) {
				verified[sid] = true
			}
		}
		if err := rows.Err(); err != nil {
			rows.Close()
			return nil, err
		}
		rows.Close()
	}
	return verified, nil
}

// DraftQuote port _draft_quote: báo giá lại giỏ nháp theo quyết định hiện tại.
func DraftQuote(ctx context.Context, db store.Querier, t *store.Ticket) (map[string]any, error) {
	basket, ok := t.Payload["draft_items"].(map[string]any)
	if t.OrderCode != nil || !ok || len(basket) == 0 {
		return nil, nil
	}
	skus := make([]string, 0, len(basket))
	for k := range basket {
		skus = append(skus, k)
	}
	sort.Strings(skus)
	prods, err := store.CollectProducts(db.Query(ctx, "SELECT "+store.ProductColumns+" FROM products WHERE sku = ANY($1)", skus))
	if err != nil {
		return nil, err
	}
	pmap := map[string]business.ProductLike{}
	for _, p := range prods {
		pmap[p.SKU] = business.ProductLike{SKU: p.SKU, Name: p.Name, Price: p.Price, Stock: p.Stock,
			WholesaleMinQty: p.WholesaleMinQty, WholesaleDiscountPct: p.WholesaleDiscountPct}
	}
	items := make([]business.QuoteItem, len(skus))
	for i, sku := range skus {
		items[i] = business.QuoteItem{SKU: sku, Qty: basket[sku]}
	}
	var approved *int64
	if t.Status == "approved" {
		if n, ok := business.StrictInt(t.Payload["approved_discount_pct"]); ok {
			approved = &n
		}
	}
	return business.ComputeQuote(pmap, items, nil, approved).AsMap(), nil
}

// StageDecisionNotices port stage_decision_notices (gọi trong transaction quyết định).
func StageDecisionNotices(ctx context.Context, tx pgx.Tx, cfg sessions.Settings, t *store.Ticket) ([]Notice, error) {
	if (t.Status != "approved" && t.Status != "rejected") || store.Truthy(t.Payload[NotifiedKey]) {
		return nil, nil
	}
	sids, err := sessionsShowingTicket(ctx, tx, t)
	if err != nil || len(sids) == 0 {
		return nil, err
	}
	var order *store.Order
	if t.OrderCode != nil {
		if order, err = store.GetOrderByCode(ctx, tx, *t.OrderCode); err != nil {
			return nil, err
		}
	}
	verified := map[string]bool{}
	if order != nil {
		if verified, err = verifiedSessionsForOrder(ctx, tx, sids, order); err != nil {
			return nil, err
		}
		if originSID, ok := t.Payload["chat_session_id"].(string); ok && originSID != "" && t.OrderCode != nil && *t.OrderCode == order.OrderCode {
			for _, sid := range sids {
				if sid == originSID {
					verified[originSID] = true
					break
				}
			}
		}
	} else {
		for _, s := range sids {
			verified[s] = true
		}
	}
	var draft map[string]any
	if order == nil {
		if draft, err = DraftQuote(ctx, tx, t); err != nil {
			return nil, err
		}
	}
	var qr map[string]any
	if order != nil && kindOf(t) == "b2b_discount" && t.Status == "approved" && payableMethods[order.PaymentMethod] &&
		order.PaymentStatus == "pending" && !closedOrder[order.OrderStatus] && order.Total > 0 {
		qr = sessions.ApprovalPaymentQR(cfg, sessions.OrderLite{OrderCode: order.OrderCode, OrderStatus: order.OrderStatus,
			PaymentStatus: order.PaymentStatus, PaymentMethod: order.PaymentMethod, Total: order.Total, Discount: order.Discount},
			t.Code, nil)
	}
	turnID := "proactive-" + t.Code
	now := time.Now()
	var notices []Notice
	for _, sid := range sids {
		var q map[string]any
		if verified[sid] {
			q = qr
		}
		text, arts := ComposeDecisionMessage(t, order, verified[sid], draft, q)
		trace := map[string]any{"turn_id": turnID, "proactive": true, "event": ProactiveEvent, "approval_code": t.Code,
			"tools": []any{}, "tool_calls": []any{}, "guardrail": nil, "artifacts": arts}
		traceJSON, _ := json.Marshal(trace)
		if _, err := tx.Exec(ctx, "INSERT INTO chat_messages (session_id, role, content, trace) VALUES ($1, 'assistant', $2, $3::jsonb)",
			sid, text, string(traceJSON)); err != nil {
			return nil, err
		}
		notices = append(notices, Notice{SessionID: sid, Text: text, TurnID: turnID, Grounding: BuildGrounding(arts)})
	}
	if _, err := tx.Exec(ctx, "UPDATE chat_sessions SET updated_at = $2 WHERE id = ANY($1)", sids, now); err != nil {
		return nil, err
	}
	t.Payload[NotifiedKey] = business.PyISOTime(now)
	list := make([]any, len(sids))
	for i, s := range sids {
		list[i] = s
	}
	t.Payload["customer_notified_sessions"] = list
	return notices, store.SaveTicket(ctx, tx, t)
}
