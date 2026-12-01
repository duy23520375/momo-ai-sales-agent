// Package sessions port be/app/services/session_store.py: lưu lượt chat, tải lịch sử và phủ
// trạng thái đơn/phiếu mới nhất lên thẻ artifact khi khách tải lại trang.
package sessions

import (
	"context"
	"fmt"
	"net/url"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"techdesk.local/be-go/internal/business"
	"techdesk.local/be-go/internal/store"
)

// Settings là cấu hình VietQR/giả lập cho phần phủ artifact.
type Settings struct {
	Bank                   business.ShopBank
	AllowPaymentSimulation bool
}

func asMap(v any) (map[string]any, bool) { m, ok := v.(map[string]any); return m, ok }

func asList(v any) []any {
	if l, ok := v.([]any); ok {
		return l
	}
	return nil
}

func str(v any) string {
	if s, ok := v.(string); ok {
		return s
	}
	return ""
}

func copyMap(m map[string]any) map[string]any {
	out := make(map[string]any, len(m))
	for k, v := range m {
		out[k] = v
	}
	return out
}

func normalizeToolChips(rawTools, rawCalls any) []any {
	out := []any{}
	if tools := asList(rawTools); len(tools) > 0 {
		for _, it := range tools {
			m, ok := asMap(it)
			if !ok {
				continue
			}
			status := "done"
			if v, ok := m["status"]; ok {
				status = business.PyStr(v)
			}
			out = append(out, map[string]any{"name": business.PyStr(valueOr(m["name"], "")), "status": status, "summary": m["summary"]})
		}
		return out
	}
	for _, it := range asList(rawCalls) {
		m, ok := asMap(it)
		if !ok {
			continue
		}
		status := "done"
		if v, ok := m["ok"]; ok && !store.Truthy(v) {
			status = "error"
		}
		out = append(out, map[string]any{"name": business.PyStr(valueOr(m["name"], "")), "status": status, "summary": m["summary"]})
	}
	return out
}

func valueOr(v, def any) any {
	if v == nil {
		return def
	}
	return v
}

// Message là một dòng chat_messages.
type Message struct {
	ID        int64
	SessionID string
	Role      string
	Content   string
	Trace     map[string]any
	CreatedAt *time.Time
}

// SerializeMessage port serialize_chat_message.
func SerializeMessage(m Message) map[string]any {
	created := business.PyISOTime(time.Now())
	if m.CreatedAt != nil {
		created = store.PyISO(*m.CreatedAt)
	}
	out := map[string]any{"id": fmt.Sprintf("msg-%d", m.ID), "role": m.Role, "text": m.Content, "created_at": created}
	if m.Role == "user" {
		var ref, u any
		if r, ok := m.Trace["image_ref"].(string); ok && business.PyStrip(r) != "" {
			ref = business.PyStrip(r)
			u = "/api/uploads/" + business.PyStrip(r)
		}
		out["image_ref"], out["image_url"] = ref, u
		out["tools"], out["guardrail"], out["artifacts"], out["latency_ms"] = []any{}, nil, []any{}, nil
	} else {
		out["image_ref"], out["image_url"] = nil, nil
		out["tools"] = normalizeToolChips(m.Trace["tools"], m.Trace["tool_calls"])
		var guard any
		if g, ok := asMap(m.Trace["guardrail"]); ok {
			guard = g
		}
		out["guardrail"] = guard
		arts := asList(m.Trace["artifacts"])
		if arts == nil {
			arts = []any{}
		}
		out["artifacts"] = arts
		var latency any
		if n, ok := business.StrictInt(m.Trace["latency_ms"]); ok {
			latency = n
		}
		out["latency_ms"] = latency
	}
	out["proactive"] = m.Role == "assistant" && m.Trace["proactive"] == true
	return out
}

// LoadMessages đọc toàn bộ tin nhắn của phiên theo id tăng.
func LoadMessages(ctx context.Context, db store.Querier, sessionID string) ([]Message, error) {
	rows, err := db.Query(ctx, `SELECT id, session_id, role, content, trace, created_at FROM chat_messages
		WHERE session_id = $1 ORDER BY id ASC`, sessionID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Message
	for rows.Next() {
		var m Message
		var trace []byte
		if err := rows.Scan(&m.ID, &m.SessionID, &m.Role, &m.Content, &trace, &m.CreatedAt); err != nil {
			return nil, err
		}
		m.Trace = store.DecodeObject(trace)
		out = append(out, m)
	}
	return out, rows.Err()
}

// ChatSession là một dòng chat_sessions.
type ChatSession struct {
	ID         string
	CustomerID *int64
	Stage      string
	Slots      map[string]any
}

// GetSession đọc chat_sessions; nil nếu chưa có.
func GetSession(ctx context.Context, db store.Querier, id string) (*ChatSession, error) {
	var s ChatSession
	var slots []byte
	err := db.QueryRow(ctx, "SELECT id, customer_id, stage, slots FROM chat_sessions WHERE id = $1", id).
		Scan(&s.ID, &s.CustomerID, &s.Stage, &slots)
	if err == pgx.ErrNoRows {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	s.Slots = store.DecodeObject(slots)
	return &s, nil
}

// LoadHistory port load_session_history.
func LoadHistory(ctx context.Context, db store.Querier, cfg Settings, sessionID string) (map[string]any, error) {
	id := business.PyStrip(sessionID)
	cs, err := GetSession(ctx, db, id)
	if err != nil {
		return nil, err
	}
	rows, err := LoadMessages(ctx, db, id)
	if err != nil {
		return nil, err
	}
	if cs == nil && len(rows) == 0 {
		return map[string]any{"session_id": id, "exists": false, "stage": "consult", "slots": map[string]any{}, "messages": []any{}}, nil
	}
	msgs := make([]map[string]any, len(rows))
	for i, r := range rows {
		msgs[i] = SerializeMessage(r)
	}
	OverlayLiveArtifactsForSession(ctx, db, cfg, id, msgs)
	stage, slots := "consult", map[string]any{}
	if cs != nil {
		stage, slots = cs.Stage, cs.Slots
	}
	list := make([]any, len(msgs))
	for i, m := range msgs {
		list[i] = m
	}
	return map[string]any{"session_id": id, "exists": true, "stage": stage, "slots": slots, "messages": list}, nil
}

// pyQuoteSlash mô phỏng urllib.parse.quote(s) (safe="/").
func pyQuoteSlash(s string) string {
	var b strings.Builder
	for _, c := range []byte(s) {
		if (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || strings.IndexByte("_.-~/", c) >= 0 {
			b.WriteByte(c)
		} else {
			fmt.Fprintf(&b, "%%%02X", c)
		}
	}
	return b.String()
}

func refreshQRAmount(art map[string]any, total int64) {
	if n, ok := store.JSONInt(art["amount"]); ok && n == total {
		return
	}
	art["amount"] = total
	raw, ok := art["url"].(string)
	if !ok || raw == "" {
		return
	}
	u, err := url.Parse(raw)
	if err != nil {
		return
	}
	parts := []string{"amount=" + pyQuoteSlash(fmt.Sprint(total))}
	for _, pair := range strings.Split(u.RawQuery, "&") {
		if pair == "" {
			continue
		}
		k, v, _ := strings.Cut(pair, "=")
		key, _ := url.QueryUnescape(k)
		val, _ := url.QueryUnescape(v)
		if key == "amount" {
			continue
		}
		parts = append(parts, pyQuoteSlash(key)+"="+pyQuoteSlash(val))
	}
	u.RawQuery = strings.Join(parts, "&")
	art["url"] = u.String()
}

// OrderLite là các cột đơn cần cho phủ artifact.
type OrderLite struct {
	OrderCode, OrderStatus, PaymentStatus, PaymentMethod string
	Total, Discount                                      int64
}

// OrderPaymentQR port _order_payment_qr.
func OrderPaymentQR(cfg Settings, o OrderLite, existing map[string]any) map[string]any {
	var qr map[string]any
	if existing != nil && business.HasTransferDetails(existing) && cfg.Bank.SetupAvailable() {
		qr = copyMap(existing)
	} else {
		qr = cfg.Bank.PaymentQRArtifact(o.Total, o.OrderCode)
	}
	refreshQRAmount(qr, o.Total)
	qr["order_status"], qr["payment_status"], qr["allow_simulation"] = o.OrderStatus, o.PaymentStatus, cfg.AllowPaymentSimulation
	return qr
}

// ApprovalPaymentQR port _approval_payment_qr.
func ApprovalPaymentQR(cfg Settings, o OrderLite, approvalCode string, existing map[string]any) map[string]any {
	qr := OrderPaymentQR(cfg, o, existing)
	qr["approval_code"] = approvalCode
	return qr
}

type ticketLite struct {
	Code, Status, Kind string
	OrderCode          *string
	Payload            map[string]any
}

var closedOrder = map[string]bool{"cancelled": true, "refund_approved": true}

// OverlayLiveArtifacts port _overlay_live_artifact_statuses (lỗi DB → giữ nguyên artifact).
func OverlayLiveArtifacts(ctx context.Context, db store.Querier, cfg Settings, messages []map[string]any) {
	OverlayLiveArtifactsForSession(ctx, db, cfg, "", messages)
}

// OverlayLiveArtifactsForSession đồng bộ artifact kèm kiểm tra quyền sở hữu đơn từ phiên tạo phiếu AP.
func OverlayLiveArtifactsForSession(ctx context.Context, db store.Querier, cfg Settings, sessionID string, messages []map[string]any) {
	orderCodes, ticketCodes := map[string]bool{}, map[string]bool{}
	verified := map[string]bool{}
	existingQRs := map[string]map[string]any{}
	type pos struct{ msg, art int }
	var approvals []pos
	for mi, msg := range messages {
		for ai, a := range asList(msg["artifacts"]) {
			art, ok := asMap(a)
			if !ok {
				continue
			}
			t := str(art["type"])
			oc := art["order_code"]
			if (t == "order" || t == "qr" || t == "vietqr") && store.Truthy(oc) {
				code := business.PyStr(oc)
				orderCodes[code] = true
				if t == "qr" || t == "vietqr" {
					existingQRs[code] = art
					verified[code] = true
				} else if _, ok := art["items_warranty"].([]any); ok {
					verified[code] = true
				}
			} else if (t == "ticket" || t == "approval") && store.Truthy(art["code"]) {
				ticketCodes[business.PyStr(art["code"])] = true
				if t == "approval" {
					approvals = append(approvals, pos{mi, ai})
				}
			}
		}
	}
	if len(orderCodes) == 0 && len(ticketCodes) == 0 {
		return
	}
	ticketMap := map[string]ticketLite{}
	orderMap := map[string]OrderLite{}
	if len(ticketCodes) > 0 {
		rows, err := db.Query(ctx, "SELECT code, status, kind, order_code, payload FROM tickets WHERE code = ANY($1)", keys(ticketCodes))
		if err != nil {
			return
		}
		for rows.Next() {
			var t ticketLite
			var payload []byte
			if err := rows.Scan(&t.Code, &t.Status, &t.Kind, &t.OrderCode, &payload); err != nil {
				rows.Close()
				return
			}
			t.Payload = store.DecodeObject(payload)
			ticketMap[t.Code] = t
		}
		if rows.Err() != nil {
			rows.Close()
			return
		}
		rows.Close()
		if sessionID != "" {
			for _, t := range ticketMap {
				if t.Kind == "approval" && t.OrderCode != nil && *t.OrderCode != "" && t.Payload["chat_session_id"] == sessionID {
					orderCodes[*t.OrderCode] = true
					verified[*t.OrderCode] = true
				}
			}
		}
	}
	if len(orderCodes) > 0 {
		rows, err := db.Query(ctx, `SELECT order_code, order_status, payment_status, total, discount, payment_method
			FROM orders WHERE order_code = ANY($1)`, keys(orderCodes))
		if err != nil {
			return
		}
		for rows.Next() {
			var o OrderLite
			if err := rows.Scan(&o.OrderCode, &o.OrderStatus, &o.PaymentStatus, &o.Total, &o.Discount, &o.PaymentMethod); err != nil {
				rows.Close()
				return
			}
			orderMap[o.OrderCode] = o
		}
		if rows.Err() != nil {
			rows.Close()
			return
		}
		rows.Close()
	}
	payable := map[string]pos{}
	for _, p := range approvals {
		art := asList(messages[p.msg]["artifacts"])[p.art].(map[string]any)
		t, ok := ticketMap[business.PyStr(art["code"])]
		if !ok || t.Kind != "approval" || t.Status != "approved" || t.OrderCode == nil || !verified[*t.OrderCode] {
			continue
		}
		o, ok := orderMap[*t.OrderCode]
		kind := "b2b_discount"
		if v, ok := t.Payload["approval_kind"]; ok {
			kind = business.PyStr(v)
		}
		if kind == "b2b_discount" && ok && (o.PaymentMethod == "vietqr" || o.PaymentMethod == "installment") &&
			o.PaymentStatus == "pending" && !closedOrder[o.OrderStatus] && o.Total > 0 {
			payable[*t.OrderCode] = p
		}
	}

	for mi, msg := range messages {
		arts := asList(msg["artifacts"])
		if len(arts) == 0 {
			continue
		}
		updated := []any{}
		for ai, a := range arts {
			art, ok := asMap(a)
			if !ok {
				continue
			}
			cp := copyMap(art)
			t := str(cp["type"])
			oc, hasOC := cp["order_code"].(string)
			if o, inMap := orderMap[oc]; (t == "order" || t == "qr" || t == "vietqr") && hasOC && inMap {
				cp["order_status"], cp["payment_status"] = o.OrderStatus, o.PaymentStatus
				if t == "order" {
					cp["total"], cp["discount"] = o.Total, o.Discount
				} else {
					qr := OrderPaymentQR(cfg, o, cp)
					if o.PaymentStatus == "pending" && !closedOrder[o.OrderStatus] &&
						(str(qr["url"]) == "" || !business.HasTransferDetails(cp)) && hasCreateOrderTool(msg) {
						msg["text"] = business.CheckoutPaymentMessage(oc, o.Total, str(qr["url"]) != "", qr["is_demo"] == true)
					}
					if _, pay := payable[oc]; pay {
						continue
					}
					cp = qr
				}
			} else if (t == "ticket" || t == "approval") && ticketMap[business.PyStr(cp["code"])].Code != "" && cp["code"] != nil {
				tk := ticketMap[business.PyStr(cp["code"])]
				cp["status"] = tk.Status
				if t == "approval" && tk.Kind == "approval" {
					kind := "b2b_discount"
					if v := tk.Payload["approval_kind"]; store.Truthy(v) {
						kind = business.PyStr(v)
					}
					preserve := msg["proactive"] == true && store.Truthy(cp["customer_message"])
					pct, pctInt := business.StrictInt(tk.Payload["approved_discount_pct"])
					if tk.Status == "approved" {
						if pctInt {
							cp["approved_discount_pct"] = pct
						}
						if !preserve {
							switch kind {
							case "receipt_review":
								if store.Truthy(tk.Payload["excess_transfer"]) {
									cp["customer_message"] = "Chủ shop đã xử lý phiếu rà soát khoản chuyển cần hoàn."
								} else {
									cp["customer_message"] = "Chủ shop đã xử lý phiếu rà soát giao dịch."
								}
							case "refund_exception":
								cp["customer_message"] = "Chủ shop đã chấp thuận yêu cầu đổi trả/hoàn tiền."
							default:
								cp["customer_message"] = "Chủ shop đã duyệt" + pctSuffix(pct, pctInt) + "."
							}
						}
						if tk.OrderCode != nil && verified[*tk.OrderCode] {
							cp["order_code"] = *tk.OrderCode
						} else if kind == "b2b_discount" && tk.OrderCode == nil && !preserve {
							if store.Truthy(tk.Payload["draft_items"]) {
								cp["customer_message"] = str(cp["customer_message"]) + " Bạn có thể yêu cầu báo giá mới rồi xác nhận để chốt đơn theo giá đã duyệt."
							} else {
								cp["customer_message"] = str(cp["customer_message"]) + " Phiếu này chưa gắn với đơn hàng."
							}
						}
					} else if tk.Status == "rejected" && !preserve {
						switch {
						case kind == "receipt_review" && store.Truthy(tk.Payload["excess_transfer"]):
							cp["customer_message"] = "Chủ shop chưa duyệt phiếu rà soát khoản chuyển cần hoàn."
						case kind == "receipt_review":
							cp["customer_message"] = "Chủ shop chưa xác nhận được giao dịch này."
						default:
							cp["customer_message"] = "Chủ shop đã từ chối yêu cầu này."
						}
					}
					if tk.OrderCode != nil {
						if p, ok := payable[*tk.OrderCode]; ok && p.msg == mi && p.art == ai {
							o := orderMap[*tk.OrderCode]
							qr := ApprovalPaymentQR(cfg, o, tk.Code, existingQRs[*tk.OrderCode])
							decision := "Chủ shop đã duyệt" + pctSuffix(pct, pctInt) + "."
							cp["customer_message"] = decision
							isDemo := qr["is_demo"] == true
							if str(qr["url"]) != "" && !isDemo {
								cp["customer_message"] = decision + " Bạn có thể thanh toán qua VietQR bên dưới."
							}
							if msg["proactive"] == true {
								text := str(msg["text"])
								lead := fmt.Sprintf("Dạ em báo tin vui: chủ shop đã duyệt%s cho đơn %s (phiếu %s) ạ. Tổng thanh toán mới của đơn là %s₫ (đã giảm %s₫).",
									pctSuffix(pct, pctInt), o.OrderCode, tk.Code, business.FormatVND(o.Total), business.FormatVND(o.Discount))
								switch {
								case isDemo:
									msg["text"] = lead + " " + business.DemoTransferNotice
								case str(qr["url"]) == "":
									msg["text"] = lead + " " + business.TransferUnavailable
								case strings.Contains(text, business.TransferUnavailable) || strings.Contains(text, business.DemoTransferNotice) || strings.Contains(text, "Vui lòng không chuyển tiền."):
									msg["text"] = lead + " Bạn có thể thanh toán qua VietQR bên dưới."
								}
							}
							updated = append(updated, cp, qr)
							continue
						}
					}
				}
			}
			updated = append(updated, cp)
		}
		msg["artifacts"] = updated
	}
}

func pctSuffix(pct int64, ok bool) string {
	if ok {
		return fmt.Sprintf(" chiết khấu %d%%", pct)
	}
	return " yêu cầu"
}

func hasCreateOrderTool(msg map[string]any) bool {
	for _, t := range asList(msg["tools"]) {
		if m, ok := asMap(t); ok && m["name"] == "create_order_with_qr" && m["status"] == "done" {
			return true
		}
	}
	return false
}

func keys(m map[string]bool) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	return out
}
