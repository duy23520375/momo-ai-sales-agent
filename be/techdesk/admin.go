package techdesk

import (
	"encoding/json"
	"fmt"
	"math"
	"net/http"
	"sort"
	"strings"
	"time"

	"encore.dev"
	"github.com/jackc/pgx/v5"

	"techdesk.local/be/api"
	"techdesk.local/be/internal/analytics"
	"techdesk.local/be/internal/approvals"
	"techdesk.local/be/internal/auth"
	"techdesk.local/be/internal/business"
	"techdesk.local/be/internal/catalog"
	"techdesk.local/be/internal/guard"
	"techdesk.local/be/internal/sessions"
	"techdesk.local/be/internal/store"
)

// Port be/app/api/admin.py: Bàn điều hành Chủ shop (/api/admin/*).

const lowStockThreshold = 5

func (s *Service) ownerAuthLimited(w http.ResponseWriter, req *http.Request) bool {
	return s.rateLimited(w, guard.Key{Route: "owner_auth", Scope: "ip", Value: s.clientIP(req)}, s.cfg.AuthRatePerIP)
}

func (s *Service) ownerOut(mode string) map[string]any {
	return map[string]any{"username": s.cfg.OwnerUsername, "name": s.cfg.OwnerName, "auth_mode": mode}
}

// AdminAuthConfig port GET /api/admin/auth/config.
//
//encore:api public raw method=GET path=/api/admin/auth/config
func (s *Service) AdminAuthConfig(w http.ResponseWriter, req *http.Request) {
	demo := s.cfg.OwnerDemoLoginEffective()
	var hint any
	if demo {
		hint = s.cfg.OwnerUsername
	}
	api.WriteJSON(w, 200, map[string]any{"demo_login_enabled": demo, "owner_name": s.cfg.OwnerName, "owner_username_hint": hint})
}

var ownerLoginFields = []api.Field{
	{Name: "username", Kind: api.KindStr, Required: true, MinLen: 1, MaxLen: 64},
	{Name: "password", Kind: api.KindStr, Required: true, MinLen: 1, MaxLen: 256},
}

// AdminLogin port POST /api/admin/auth/login.
//
//encore:api public raw method=POST path=/api/admin/auth/login
func (s *Service) AdminLogin(w http.ResponseWriter, req *http.Request) {
	if s.ownerAuthLimited(w, req) {
		return
	}
	body, ok := api.ReadJSONBody(w, req, jsonBodyLimit, ownerLoginFields)
	if !ok {
		return
	}
	if !auth.VerifyOwnerCredentials(body.StrOr("username", ""), body.StrOr("password", ""), s.cfg.OwnerUsername, s.cfg.OwnerPassword) {
		api.WriteDetailError(w, 401, "Tài khoản hoặc mật khẩu Chủ shop chưa đúng.", nil)
		return
	}
	api.WriteJSON(w, 200, map[string]any{"token": s.signer.IssueOwnerToken("password", s.cfg.OwnerPassword, time.Now()),
		"owner": s.ownerOut("password")})
}

// AdminDemoLogin port POST /api/admin/auth/demo.
//
//encore:api public raw method=POST path=/api/admin/auth/demo
func (s *Service) AdminDemoLogin(w http.ResponseWriter, req *http.Request) {
	if s.ownerAuthLimited(w, req) {
		return
	}
	if !s.cfg.OwnerDemoLoginEffective() {
		api.WriteDetailError(w, 403, "Chế độ vào nhanh Chủ shop cho Giám khảo đang tắt ở môi trường này.", nil)
		return
	}
	api.WriteJSON(w, 200, map[string]any{"token": s.signer.IssueOwnerToken("demo", s.cfg.OwnerPassword, time.Now()),
		"owner": s.ownerOut("demo")})
}

// AdminMe port GET /api/admin/me.
//
//encore:api public raw method=GET path=/api/admin/me
func (s *Service) AdminMe(w http.ResponseWriter, req *http.Request) {
	if o := s.requireOwner(w, req); o != nil {
		api.WriteJSON(w, 200, map[string]any{"username": o.Username, "name": o.Name, "auth_mode": o.AuthMode})
	}
}

// AdminOverview port GET /api/admin/overview.
//
//encore:api public raw method=GET path=/api/admin/overview
func (s *Service) AdminOverview(w http.ResponseWriter, req *http.Request) {
	if s.requireOwner(w, req) == nil {
		return
	}
	ctx := req.Context()
	db := s.store.Pool()
	var t [6]int64
	if err := db.QueryRow(ctx, `SELECT
		count(id) FILTER (WHERE kind = 'approval' AND status IN ('pending','open')),
		count(id) FILTER (WHERE kind = 'approval' AND status IN ('pending','open') AND coalesce(payload->>'approval_kind','b2b_discount') = 'b2b_discount'),
		count(id) FILTER (WHERE kind = 'approval' AND status IN ('pending','open') AND coalesce(payload->>'approval_kind','b2b_discount') = 'receipt_review'),
		count(id) FILTER (WHERE kind = 'approval' AND status IN ('pending','open') AND coalesce(payload->>'approval_kind','b2b_discount') = 'refund_exception'),
		count(id) FILTER (WHERE kind = 'approval' AND status IN ('pending','open') AND payload->>'unmatched_transfer' = 'true'),
		count(id) FILTER (WHERE kind = 'warranty' AND status IN ('open','in_progress'))
		FROM tickets`).Scan(&t[0], &t[1], &t[2], &t[3], &t[4], &t[5]); err != nil {
		s.internalError(w, "overview tickets", err)
		return
	}
	var o [6]int64
	if err := db.QueryRow(ctx, `SELECT count(id),
		count(id) FILTER (WHERE order_status NOT IN ('cancelled','refund_approved') AND payment_status = 'paid'),
		count(id) FILTER (WHERE order_status NOT IN ('cancelled','refund_approved') AND payment_status = 'review_required'),
		count(id) FILTER (WHERE order_status NOT IN ('cancelled','refund_approved') AND payment_status NOT IN ('paid','review_required')),
		coalesce(sum(total) FILTER (WHERE order_status NOT IN ('cancelled','refund_approved') AND payment_status = 'paid'), 0),
		coalesce(sum(total) FILTER (WHERE order_status NOT IN ('cancelled','refund_approved') AND payment_status NOT IN ('paid','review_required')), 0)
		FROM orders`).Scan(&o[0], &o[1], &o[2], &o[3], &o[4], &o[5]); err != nil {
		s.internalError(w, "overview orders", err)
		return
	}
	var p [3]int64
	if err := db.QueryRow(ctx, `SELECT count(sku), count(sku) FILTER (WHERE stock <= 0),
		count(sku) FILTER (WHERE stock > 0 AND stock <= $1) FROM products`, lowStockThreshold).Scan(&p[0], &p[1], &p[2]); err != nil {
		s.internalError(w, "overview products", err)
		return
	}
	var sessionsCount int64
	if err := db.QueryRow(ctx, "SELECT count(id) FROM chat_sessions").Scan(&sessionsCount); err != nil {
		s.internalError(w, "overview sessions", err)
		return
	}
	var m [4]int64
	var avg *float64
	if err := db.QueryRow(ctx, `SELECT count(id),
		count(id) FILTER (WHERE trace->'guardrail'->>'passed' = 'true'),
		count(id) FILTER (WHERE trace->'guardrail'->>'passed' = 'true' AND trace->'guardrail'->>'retried' = 'true'),
		count(id) FILTER (WHERE trace->'guardrail'->>'passed' = 'false'),
		avg(CASE WHEN trace->>'latency_ms' ~ '^\d+$' THEN (trace->>'latency_ms')::integer END)::float8
		FROM chat_messages WHERE role = 'assistant'`).Scan(&m[0], &m[1], &m[2], &m[3], &avg); err != nil {
		s.internalError(w, "overview messages", err)
		return
	}
	avgLatency := int64(0)
	if avg != nil {
		avgLatency = int64(math.RoundToEven(*avg))
	}
	api.WriteJSON(w, 200, map[string]any{
		"pending_approvals_count": t[0], "pending_b2b_count": t[1], "pending_receipt_count": t[2],
		"pending_refund_count": t[3], "unmatched_transfers_count": t[4], "orders_total_count": o[0],
		"paid_orders_count": o[1], "pending_orders_count": o[3], "review_required_orders_count": o[2],
		"paid_revenue_vnd": o[4], "pending_revenue_vnd": o[5], "products_total_count": p[0],
		"out_of_stock_count": p[1], "low_stock_count": p[2], "open_warranty_count": t[5],
		"sessions_total_count": sessionsCount, "turns_total_count": m[0], "guardrail_passed_count": m[1],
		"guardrail_retried_count": m[2], "guardrail_blocked_count": m[3], "avg_latency_ms": avgLatency,
		"system": map[string]any{"llm_mode": s.cfg.LLMModeEffective(), "allow_payment_simulation": s.cfg.AllowPaymentSimulation,
			"webhook_configured": business.PyStrip(s.cfg.PaymentWebhookAPIKey) != ""},
	})
}

func receiptRow(r store.Receipt) map[string]any {
	return map[string]any{"tx_ref": r.TxRef, "order_code": r.OrderCode, "amount": r.Amount, "content": r.Content,
		"risk_status": orStr(r.RiskStatus, "valid"), "risk_reason": r.RiskReason, "created_at": store.PyISOPtr(r.CreatedAt)}
}

func orStr(s, def string) string {
	if s == "" {
		return def
	}
	return s
}

func collectReceipts(rows pgx.Rows, err error) ([]store.Receipt, error) {
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []store.Receipt
	for rows.Next() {
		var r store.Receipt
		if err := rows.Scan(&r.ID, &r.OrderCode, &r.TxRef, &r.Amount, &r.Content, &r.RiskStatus, &r.RiskReason, &r.CreatedAt); err != nil {
			return nil, err
		}
		out = append(out, r)
	}
	return out, rows.Err()
}

const receiptCols = "id, order_code, tx_ref, amount, content, risk_status, risk_reason, created_at"

// AdminListApprovals port GET /api/admin/approvals (kèm ngữ cảnh đơn/giỏ và sổ phụ).
//
//encore:api public raw method=GET path=/api/admin/approvals
func (s *Service) AdminListApprovals(w http.ResponseWriter, req *http.Request) {
	if s.requireOwner(w, req) == nil {
		return
	}
	var errs api.Errs
	status, hasStatus := api.QueryString(req, &errs, "status", 0)
	kind, hasKind := api.QueryString(req, &errs, "approval_kind", 0)
	limit := api.QueryInt(req, &errs, "limit", 30, api.I64(1), api.I64(100))
	if errs.Write(w) {
		return
	}
	var sp, kp *string
	if hasStatus {
		sp = &status
	}
	if hasKind {
		kp = &kind
	}
	ctx := req.Context()
	db := s.store.Pool()
	base, tickets, err := approvals.ListWithTickets(ctx, db, sp, kp, limit)
	if err != nil {
		s.writeDomainError(w, "admin approvals", err)
		return
	}
	items := base["items"].([]any)
	byID := map[int64]*store.Ticket{}
	orderSet, txSet, skuSet := map[string]bool{}, map[string]bool{}, map[string]bool{}
	for _, t := range tickets {
		byID[t.ID] = t
		if t.OrderCode != nil && *t.OrderCode != "" {
			orderSet[*t.OrderCode] = true
		}
		if store.Truthy(t.Payload["tx_ref"]) {
			txSet[business.PyStr(t.Payload["tx_ref"])] = true
		}
		if tr, ok := t.Payload["transfer"].(map[string]any); ok && store.Truthy(tr["tx_ref"]) {
			txSet[business.PyStr(tr["tx_ref"])] = true
		}
		if t.OrderCode == nil {
			if basket, ok := t.Payload["draft_items"].(map[string]any); ok {
				for sku := range basket {
					if business.PyStrip(sku) != "" {
						skuSet[strings.ToUpper(business.PyStrip(sku))] = true
					}
				}
			}
		}
	}
	orderByCode := map[string]*store.Order{}
	custByID := map[int64]*store.Customer{}
	if len(orderSet) > 0 {
		orders, err := store.CollectOrders(db.Query(ctx, "SELECT "+store.OrderColumns+" FROM orders WHERE order_code = ANY($1)", keysOf(orderSet)))
		if err != nil {
			s.internalError(w, "admin approvals orders", err)
			return
		}
		custIDSet := map[int64]bool{}
		var custIDs []int64
		for _, o := range orders {
			orderByCode[o.OrderCode] = o
			if o.CustomerID != nil && !custIDSet[*o.CustomerID] {
				custIDSet[*o.CustomerID] = true
				custIDs = append(custIDs, *o.CustomerID)
			}
		}
		if len(custIDs) > 0 {
			custByID, err = store.GetCustomersByIDs(ctx, db, custIDs)
			if err != nil {
				s.internalError(w, "admin approvals customers", err)
				return
			}
		}
	}
	products := map[string]business.ProductLike{}
	if len(skuSet) > 0 {
		prods, err := store.CollectProducts(db.Query(ctx, "SELECT "+store.ProductColumns+" FROM products WHERE sku = ANY($1)", keysOf(skuSet)))
		if err != nil {
			s.internalError(w, "admin approvals products", err)
			return
		}
		for _, p := range prods {
			products[strings.ToUpper(p.SKU)] = business.ProductLike{SKU: p.SKU, Name: p.Name, Price: p.Price, Stock: p.Stock,
				WholesaleMinQty: p.WholesaleMinQty, WholesaleDiscountPct: p.WholesaleDiscountPct}
		}
	}
	var receipts []store.Receipt
	if len(orderSet) > 0 || len(txSet) > 0 {
		receipts, err = collectReceipts(db.Query(ctx, "SELECT "+receiptCols+` FROM payment_receipts
			WHERE order_code = ANY($1) OR tx_ref = ANY($2) ORDER BY id DESC`, keysOf(orderSet), keysOf(txSet)))
		if err != nil {
			s.internalError(w, "admin approvals receipts", err)
			return
		}
	}
	for _, it := range items {
		item := it.(map[string]any)
		id, _ := store.JSONInt(item["id"])
		t := byID[id]
		if t == nil {
			continue
		}
		kind, _ := item["approval_kind"].(string)
		pct := pctForPreview(item)
		var orderCtx any
		if oc, _ := item["order_code"].(string); oc != "" && orderByCode[oc] != nil {
			o := orderByCode[oc]
			var custName, custPhone, custType any
			if o.CustomerID != nil {
				if c := custByID[*o.CustomerID]; c != nil {
					custName, custPhone, custType = c.Name, c.Phone, c.CustomerType
				}
			}
			var pd, pt any
			if kind == "b2b_discount" && pct != nil && *pct >= 1 && *pct <= business.MaxB2BApprovalDiscountPct && o.PaymentStatus == "pending" {
				d, tot := business.DiscountedTotals(o.Subtotal, *pct)
				pd, pt = d, tot
			}
			orderCtx = map[string]any{"order_code": o.OrderCode, "subtotal": o.Subtotal, "discount": o.Discount, "total": o.Total,
				"payment_method": o.PaymentMethod, "installment_months": o.InstallmentMonths, "payment_status": o.PaymentStatus,
				"order_status": o.OrderStatus, "customer_name": custName, "customer_phone": custPhone, "customer_type": custType,
				"items": nonNilAny(store.DecodeAny(o.Items)), "created_at": store.PyISOPtr(o.CreatedAt),
				"preview_discount_vnd": pd, "preview_total_vnd": pt}
		} else if basket, ok := t.Payload["draft_items"].(map[string]any); item["order_code"] == nil && ok {
			qitems := basketItems(basket)
			if len(qitems) > 0 && len(products) > 0 {
				bq := business.ComputeQuote(products, qitems, nil, nil)
				if len(bq.Warnings) == 0 && len(bq.Lines) > 0 {
					var pd, pt any
					if kind == "b2b_discount" && pct != nil && *pct >= 1 && *pct <= business.MaxB2BApprovalDiscountPct {
						pq := business.ComputeQuote(products, qitems, nil, pct)
						pd, pt = pq.Discount, pq.Total
					}
					orderCtx = map[string]any{"order_code": "Giỏ hàng chờ chốt", "subtotal": bq.Subtotal, "discount": bq.Discount,
						"total": bq.Total, "payment_method": "vietqr", "installment_months": nil, "payment_status": "pending",
						"order_status": "draft", "customer_name": nil, "customer_phone": nil, "customer_type": nil,
						"items": bq.Lines, "created_at": nil, "preview_discount_vnd": pd, "preview_total_vnd": pt}
				}
			}
		}
		var receiptCtx any
		if kind == "receipt_review" {
			var imageRef, imageURL any
			if r, ok := t.Payload["image_ref"].(string); ok && business.PyStrip(r) != "" {
				imageRef, imageURL = business.PyStrip(r), "/api/uploads/"+business.PyStrip(r)
			}
			txRef := ""
			if store.Truthy(t.Payload["tx_ref"]) {
				txRef = business.PyStr(t.Payload["tx_ref"])
			} else if tr, ok := item["transfer"].(map[string]any); ok && tr["tx_ref"] != nil {
				txRef = business.PyStr(tr["tx_ref"])
			}
			ledger := []any{}
			oc, _ := item["order_code"].(string)
			for _, r := range receipts {
				if (oc != "" && r.OrderCode == oc) || (txRef != "" && r.TxRef == txRef) {
					ledger = append(ledger, receiptRow(r))
				}
			}
			var extracted, risk, reason, tx any
			if e, ok := t.Payload["extracted"].(map[string]any); ok {
				extracted = e
			}
			if store.Truthy(t.Payload["receipt_risk"]) {
				risk = business.PyStr(t.Payload["receipt_risk"])
			}
			if store.Truthy(t.Payload["risk_reason"]) {
				reason = business.PyStr(t.Payload["risk_reason"])
			}
			if txRef != "" {
				tx = txRef
			}
			receiptCtx = map[string]any{"image_ref": imageRef, "image_url": imageURL, "receipt_risk": risk, "risk_reason": reason,
				"tx_ref": tx, "extracted": extracted, "ledger_rows": ledger}
		}
		item["order_context"] = orderCtx
		item["receipt_context"] = receiptCtx
	}
	api.WriteJSON(w, 200, base)
}

func pctForPreview(item map[string]any) *int64 {
	for _, k := range []string{"approved_discount_pct", "requested_discount_pct"} {
		if n, ok := store.JSONInt(item[k]); ok && n != 0 {
			return &n
		}
	}
	return nil
}

func basketItems(basket map[string]any) []business.QuoteItem {
	skus := make([]string, 0, len(basket))
	for k := range basket {
		skus = append(skus, k)
	}
	sort.Strings(skus)
	var out []business.QuoteItem
	for _, sku := range skus {
		if q, ok := business.StrictInt(basket[sku]); ok && q > 0 {
			out = append(out, business.QuoteItem{SKU: sku, Qty: q})
		}
	}
	return out
}

func keysOf(m map[string]bool) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

func nonNilAny(v any) any {
	if v == nil {
		return []any{}
	}
	return v
}

// AdminPreviewDiscount port GET /api/admin/approvals/{code}/preview-discount.
//
//encore:api public raw method=GET path=/api/admin/approvals/:code/preview-discount
func (s *Service) AdminPreviewDiscount(w http.ResponseWriter, req *http.Request) {
	s.previewDiscount(w, req, encore.CurrentRequest().PathParams.Get("code"))
}

func (s *Service) previewDiscount(w http.ResponseWriter, req *http.Request, rawCode string) {
	if s.requireOwner(w, req) == nil {
		return
	}
	var errs api.Errs
	if _, ok := api.QueryValues(req)["pct"]; !ok {
		errs.Add(api.Missing("query", "pct"))
	}
	pct := api.QueryInt(req, &errs, "pct", 0, api.I64(1), api.I64(business.MaxB2BApprovalDiscountPct))
	if errs.Write(w) {
		return
	}
	code := business.NormalizeApprovalCode(rawCode)
	if code == "" {
		api.WriteDetailError(w, 400, "Mã yêu cầu duyệt phải có dạng AP-xxxx.", nil)
		return
	}
	ctx := req.Context()
	db := s.store.Pool()
	t, err := store.ScanTicket(db.QueryRow(ctx, "SELECT "+store.TicketColumns+" FROM tickets WHERE code = $1 AND kind = 'approval' LIMIT 1", code))
	if err != nil {
		s.internalError(w, "preview discount", err)
		return
	}
	if t == nil {
		api.WriteDetailError(w, 404, fmt.Sprintf("Không tìm thấy yêu cầu duyệt %s.", code), nil)
		return
	}
	if t.OrderCode == nil || *t.OrderCode == "" {
		basket, ok := t.Payload["draft_items"].(map[string]any)
		if !ok || len(basket) == 0 {
			api.WriteDetailError(w, 409, "Phiếu duyệt này chưa gắn với đơn hàng hoặc giỏ hàng báo giá.", nil)
			return
		}
		qitems := basketItems(basket)
		skuSet := map[string]bool{}
		for _, it := range qitems {
			if s := strings.ToUpper(business.PyStrip(it.SKU)); s != "" {
				skuSet[s] = true
			}
		}
		prods, err := store.CollectProducts(db.Query(ctx, "SELECT "+store.ProductColumns+" FROM products WHERE sku = ANY($1)", keysOf(skuSet)))
		if err != nil {
			s.internalError(w, "preview discount products", err)
			return
		}
		pm := map[string]business.ProductLike{}
		for _, p := range prods {
			pm[strings.ToUpper(p.SKU)] = business.ProductLike{SKU: p.SKU, Name: p.Name, Price: p.Price, Stock: p.Stock,
				WholesaleMinQty: p.WholesaleMinQty, WholesaleDiscountPct: p.WholesaleDiscountPct}
		}
		q := business.ComputeQuote(pm, qitems, nil, &pct)
		api.WriteJSON(w, 200, map[string]any{"code": code, "order_code": "Giỏ hàng chờ chốt", "subtotal": q.Subtotal,
			"discount_pct": pct, "discount_vnd": q.Discount, "total_vnd": q.Total})
		return
	}
	o, err := store.GetOrderByCode(ctx, db, *t.OrderCode)
	if err != nil {
		s.internalError(w, "preview discount order", err)
		return
	}
	if o == nil {
		api.WriteDetailError(w, 404, fmt.Sprintf("Không tìm thấy đơn hàng %s.", *t.OrderCode), nil)
		return
	}
	d, tot := business.DiscountedTotals(o.Subtotal, pct)
	api.WriteJSON(w, 200, map[string]any{"code": code, "order_code": o.OrderCode, "subtotal": o.Subtotal, "discount_pct": pct,
		"discount_vnd": d, "total_vnd": tot})
}

// AdminApprove port POST /api/admin/approvals/{code}/approve.
//
//encore:api public raw method=POST path=/api/admin/approvals/:code/approve
func (s *Service) AdminApprove(w http.ResponseWriter, req *http.Request) {
	s.decide(w, req, encore.CurrentRequest().PathParams.Get("code"), "approved")
}

// AdminReject port POST /api/admin/approvals/{code}/reject.
//
//encore:api public raw method=POST path=/api/admin/approvals/:code/reject
func (s *Service) AdminReject(w http.ResponseWriter, req *http.Request) {
	s.decide(w, req, encore.CurrentRequest().PathParams.Get("code"), "rejected")
}

// adminOrderPaymentFilter dựng điều kiện lọc theo trạng thái thanh toán. Đơn đã hủy/hoàn không còn
// "chờ"/"đã" thanh toán nên bị loại, khớp cách đếm của ô tổng quan (AdminOverview).
func adminOrderPaymentFilter(ps string, args []any) ([]string, []any, bool) {
	clean := strings.ToLower(business.PyStrip(ps))
	if clean == "" {
		return nil, args, true
	}
	if clean != "pending" && clean != "paid" && clean != "review_required" {
		return nil, args, false
	}
	args = append(args, clean)
	return []string{fmt.Sprintf("o.payment_status = $%d", len(args)),
		"o.order_status NOT IN ('cancelled','refund_approved')"}, args, true
}

// AdminOrders port GET /api/admin/orders.
//
//encore:api public raw method=GET path=/api/admin/orders
func (s *Service) AdminOrders(w http.ResponseWriter, req *http.Request) {
	if s.requireOwner(w, req) == nil {
		return
	}
	var errs api.Errs
	ps, hasPS := api.QueryString(req, &errs, "payment_status", 0)
	q, _ := api.QueryString(req, &errs, "q", 120)
	limit := api.QueryInt(req, &errs, "limit", 40, api.I64(1), api.I64(100))
	if errs.Write(w) {
		return
	}
	if !hasPS {
		ps = ""
	}
	where, args, ok := adminOrderPaymentFilter(ps, nil)
	if !ok {
		api.WriteDetailError(w, 400, "Trạng thái thanh toán không hợp lệ.", nil)
		return
	}
	if clean := business.PyStrip(q); clean != "" {
		args = append(args, "%"+catalog.EscapeILike(clean)+"%")
		n := len(args)
		where = append(where, fmt.Sprintf(`(o.order_code ILIKE $%d ESCAPE '\' OR o.shipping_address ILIKE $%d ESCAPE '\'
			OR c.name ILIKE $%d ESCAPE '\' OR c.phone ILIKE $%d ESCAPE '\')`, n, n, n, n))
	}
	cond := ""
	if len(where) > 0 {
		cond = " WHERE " + strings.Join(where, " AND ")
	}
	ctx := req.Context()
	db := s.store.Pool()
	var total int64
	if err := db.QueryRow(ctx, "SELECT count(o.id) FROM orders o LEFT JOIN customers c ON o.customer_id = c.id"+cond, args...).Scan(&total); err != nil {
		s.internalError(w, "admin orders count", err)
		return
	}
	cols := "o." + strings.ReplaceAll(strings.Join(strings.Fields(store.OrderColumns), " "), ", ", ", o.")
	rows, err := db.Query(ctx, "SELECT "+cols+", c.name, c.phone, c.customer_type FROM orders o LEFT JOIN customers c ON o.customer_id = c.id"+
		cond+fmt.Sprintf(" ORDER BY o.id DESC LIMIT $%d", len(args)+1), append(args, limit)...)
	if err != nil {
		s.internalError(w, "admin orders", err)
		return
	}
	type row struct {
		o                  *store.Order
		name, phone, ctype *string
	}
	var list []row
	for rows.Next() {
		var o store.Order
		var items []byte
		var r row
		if err := rows.Scan(&o.ID, &o.OrderCode, &o.CustomerID, &items, &o.Subtotal, &o.Discount, &o.Total, &o.PaymentMethod,
			&o.InstallmentMonths, &o.PaymentStatus, &o.OrderStatus, &o.ShippingAddress, &o.CreatedAt, &r.name, &r.phone, &r.ctype); err != nil {
			rows.Close()
			s.internalError(w, "admin orders scan", err)
			return
		}
		o.Items = store.CompactJSON(items, "[]")
		r.o = &o
		list = append(list, r)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		s.internalError(w, "admin orders rows", err)
		return
	}
	rows.Close()
	codes := make([]string, len(list))
	for i, r := range list {
		codes[i] = r.o.OrderCode
	}
	byOrder := map[string][]any{}
	if len(codes) > 0 {
		recs, err := collectReceipts(db.Query(ctx, "SELECT "+receiptCols+" FROM payment_receipts WHERE order_code = ANY($1) ORDER BY id DESC", codes))
		if err != nil {
			s.internalError(w, "admin orders receipts", err)
			return
		}
		for _, r := range recs {
			byOrder[r.OrderCode] = append(byOrder[r.OrderCode], receiptRow(r))
		}
	}
	items := make([]any, len(list))
	for i, r := range list {
		rec := byOrder[r.o.OrderCode]
		if rec == nil {
			rec = []any{}
		}
		items[i] = map[string]any{"order_code": r.o.OrderCode, "subtotal": r.o.Subtotal, "discount": r.o.Discount,
			"total": r.o.Total, "payment_method": r.o.PaymentMethod, "installment_months": r.o.InstallmentMonths,
			"payment_status": r.o.PaymentStatus, "order_status": r.o.OrderStatus, "shipping_address": r.o.ShippingAddress,
			"customer_name": r.name, "customer_phone": r.phone, "customer_type": r.ctype,
			"items": nonNilAny(store.DecodeAny(r.o.Items)), "receipts": rec, "created_at": store.PyISOPtr(r.o.CreatedAt)}
	}
	api.WriteJSON(w, 200, map[string]any{"items": items, "total": total})
}

// AdminInventory port GET /api/admin/inventory.
//
//encore:api public raw method=GET path=/api/admin/inventory
func (s *Service) AdminInventory(w http.ResponseWriter, req *http.Request) {
	if s.requireOwner(w, req) == nil {
		return
	}
	var errs api.Errs
	filter, hasFilter := api.QueryString(req, &errs, "stock_filter", 0)
	if !hasFilter {
		filter = "all"
	} else if filter != "all" && filter != "alert" && filter != "out_of_stock" && filter != "low_stock" {
		errs.Add(api.ValidationErrorItem{Type: "literal_error", Loc: []any{"query", "stock_filter"}, Input: filter,
			Msg: "Input should be 'all', 'alert', 'out_of_stock' or 'low_stock'",
			Ctx: map[string]any{"expected": "'all', 'alert', 'out_of_stock' or 'low_stock'"}})
	}
	q, _ := api.QueryString(req, &errs, "q", 120)
	limit := api.QueryInt(req, &errs, "limit", 60, api.I64(1), api.I64(100))
	if errs.Write(w) {
		return
	}
	ctx := req.Context()
	db := s.store.Pool()
	all, err := store.CollectProducts(db.Query(ctx, "SELECT "+store.ProductColumns+" FROM products ORDER BY stock ASC, sku ASC"))
	if err != nil {
		s.internalError(w, "inventory", err)
		return
	}
	bySKU := map[string]store.Product{}
	for _, p := range all {
		bySKU[p.SKU] = p
	}
	rows, err := db.Query(ctx, "SELECT src_id, dst_id FROM kb_edges WHERE src_type = 'product' AND dst_type = 'product' AND rel = 'REPLACES' ORDER BY id")
	if err != nil {
		s.internalError(w, "inventory edges", err)
		return
	}
	repl := map[string][]string{}
	for rows.Next() {
		var src, dst string
		if err := rows.Scan(&src, &dst); err != nil {
			rows.Close()
			s.internalError(w, "inventory edges scan", err)
			return
		}
		repl[dst] = append(repl[dst], src)
		repl[src] = append(repl[src], dst)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		s.internalError(w, "inventory edges rows", err)
		return
	}
	rows.Close()
	var outCount, lowCount int64
	for _, p := range all {
		if p.Stock <= 0 {
			outCount++
		} else if p.Stock <= lowStockThreshold {
			lowCount++
		}
	}
	cleanQ := strings.ToLower(business.PyStrip(q))
	var filtered []store.Product
	for _, p := range all {
		switch {
		case filter == "out_of_stock" && p.Stock > 0,
			filter == "low_stock" && !(p.Stock > 0 && p.Stock <= lowStockThreshold),
			filter == "alert" && p.Stock > lowStockThreshold:
			continue
		}
		if cleanQ != "" && !strings.Contains(strings.ToLower(fmt.Sprintf("%s %s %s %s", p.SKU, p.Name, p.Category, p.Brand)), cleanQ) {
			continue
		}
		filtered = append(filtered, p)
	}
	items := []any{}
	for i, p := range filtered {
		if int64(i) >= limit {
			break
		}
		hints := inventoryReplacements(p, repl, bySKU, all)
		items = append(items, map[string]any{"sku": p.SKU, "name": p.Name, "category": p.Category, "brand": p.Brand,
			"price": p.Price, "stock": p.Stock, "warranty_months": p.WarrantyMonths, "replacements": hints})
	}
	api.WriteJSON(w, 200, map[string]any{"items": items, "total": len(filtered), "out_of_stock_count": outCount, "low_stock_count": lowCount})
}

// inventoryReplacements gợi ý mã thay thế còn hàng: ưu tiên cạnh REPLACES của đồ thị tri thức; nếu đồ thị
// không có (phần lớn SKU sắp hết) thì lấy tối đa 2 sản phẩm cùng nhóm còn hàng, giá gần nhất.
func inventoryReplacements(p store.Product, repl map[string][]string, bySKU map[string]store.Product, all []store.Product) []any {
	seen := map[string]bool{p.SKU: true}
	hints := []any{}
	add := func(rp store.Product) {
		hints = append(hints, map[string]any{"sku": rp.SKU, "name": rp.Name, "price": rp.Price, "stock": rp.Stock})
	}
	for _, r := range repl[p.SKU] {
		if seen[r] {
			continue
		}
		seen[r] = true
		if rp, ok := bySKU[r]; ok && rp.Stock > 0 {
			add(rp)
		}
	}
	if len(hints) > 0 {
		return hints
	}
	var same []store.Product
	for _, c := range all {
		if !seen[c.SKU] && c.Category == p.Category && c.Stock > lowStockThreshold {
			same = append(same, c)
		}
	}
	gap := func(c store.Product) int64 {
		if d := c.Price - p.Price; d >= 0 {
			return d
		}
		return p.Price - c.Price
	}
	sort.SliceStable(same, func(i, j int) bool {
		if gap(same[i]) != gap(same[j]) {
			return gap(same[i]) < gap(same[j])
		}
		return same[i].SKU < same[j].SKU
	})
	for i := 0; i < len(same) && i < 2; i++ {
		add(same[i])
	}
	return hints
}

func warrantyOut(t *store.Ticket) map[string]any {
	var oc, sku, phone any
	if t.OrderCode != nil {
		oc = *t.OrderCode
	}
	if store.Truthy(t.Payload["sku"]) {
		sku = business.PyStr(t.Payload["sku"])
	}
	if store.Truthy(t.Payload["customer_phone"]) {
		phone = business.PyStr(t.Payload["customer_phone"])
	}
	created := business.PyISOTime(time.Now())
	if t.CreatedAt != nil {
		created = store.PyISO(*t.CreatedAt)
	}
	comments := t.Comments
	if comments == nil {
		comments = []any{}
	}
	return map[string]any{"code": t.Code, "order_code": oc, "status": t.Status, "priority": t.Priority, "summary": t.Summary,
		"sku": sku, "customer_phone": phone, "comments": comments, "created_at": created}
}

var warrantyStatuses = map[string]bool{"open": true, "in_progress": true, "resolved": true, "closed": true}

// AdminTickets port GET /api/admin/tickets.
//
//encore:api public raw method=GET path=/api/admin/tickets
func (s *Service) AdminTickets(w http.ResponseWriter, req *http.Request) {
	if s.requireOwner(w, req) == nil {
		return
	}
	var errs api.Errs
	status, hasStatus := api.QueryString(req, &errs, "status", 0)
	limit := api.QueryInt(req, &errs, "limit", 30, api.I64(1), api.I64(100))
	if errs.Write(w) {
		return
	}
	cond := "kind = 'warranty'"
	var args []any
	if hasStatus && business.PyStrip(status) != "" {
		n := strings.ToLower(business.PyStrip(status))
		if !warrantyStatuses[n] {
			api.WriteDetailError(w, 400, "Trạng thái phiếu bảo hành không hợp lệ.", nil)
			return
		}
		args = append(args, n)
		cond += " AND status = $1"
	}
	ctx := req.Context()
	var total int64
	if err := s.store.Pool().QueryRow(ctx, "SELECT count(id) FROM tickets WHERE "+cond, args...).Scan(&total); err != nil {
		s.internalError(w, "admin tickets count", err)
		return
	}
	tickets, err := store.CollectTickets(s.store.Pool().Query(ctx, "SELECT "+store.TicketColumns+" FROM tickets WHERE "+cond+
		fmt.Sprintf(" ORDER BY id DESC LIMIT $%d", len(args)+1), append(args, limit)...))
	if err != nil {
		s.internalError(w, "admin tickets", err)
		return
	}
	items := make([]any, len(tickets))
	for i, t := range tickets {
		items[i] = warrantyOut(t)
	}
	api.WriteJSON(w, 200, map[string]any{"items": items, "total": total})
}

var ticketUpdateFields = []api.Field{
	{Name: "status", Kind: api.KindStr, Required: true, Literals: []string{"open", "in_progress", "resolved", "closed"}},
	{Name: "owner_note", Kind: api.KindStr, Nullable: true, MaxLen: 1000},
}

// AdminUpdateTicket port PATCH /api/admin/tickets/{code}.
//
//encore:api public raw method=PATCH path=/api/admin/tickets/:code
func (s *Service) AdminUpdateTicket(w http.ResponseWriter, req *http.Request) {
	s.updateTicket(w, req, encore.CurrentRequest().PathParams.Get("code"))
}

func (s *Service) updateTicket(w http.ResponseWriter, req *http.Request, rawCode string) {
	if s.requireOwner(w, req) == nil {
		return
	}
	body, ok := api.ReadJSONBody(w, req, jsonBodyLimit, ticketUpdateFields)
	if !ok {
		return
	}
	code := business.NormalizeTicketCode(rawCode)
	if code == "" {
		api.WriteDetailError(w, 400, "Mã phiếu bảo hành phải có dạng BH-xxxx.", nil)
		return
	}
	ctx := req.Context()
	var out map[string]any
	var notFound bool
	err := pgx.BeginFunc(ctx, s.store.Pool(), func(tx pgx.Tx) error {
		t, err := store.ScanTicket(tx.QueryRow(ctx, "SELECT "+store.TicketColumns+" FROM tickets WHERE code = $1 AND kind = 'warranty' FOR UPDATE", code))
		if err != nil {
			return err
		}
		if t == nil {
			notFound = true
			return nil
		}
		t.Status = body.StrOr("status", "")
		if note := business.PyStrip(body.StrOr("owner_note", "")); note != "" {
			t.Comments = append(t.Comments, map[string]any{"text": fmt.Sprintf("[Chủ shop · %s] %s", t.Status, note),
				"created_at": business.PyISOTime(time.Now())})
		}
		if err := store.SaveTicket(ctx, tx, t); err != nil {
			return err
		}
		out = warrantyOut(t)
		return nil
	})
	if err != nil {
		s.internalError(w, "update ticket", err)
		return
	}
	if notFound {
		api.WriteDetailError(w, 404, fmt.Sprintf("Không tìm thấy phiếu %s.", code), nil)
		return
	}
	api.WriteJSON(w, 200, out)
}

// AdminTraces port GET /api/admin/traces.
//
//encore:api public raw method=GET path=/api/admin/traces
func (s *Service) AdminTraces(w http.ResponseWriter, req *http.Request) {
	if s.requireOwner(w, req) == nil {
		return
	}
	var errs api.Errs
	flaggedRaw, hasFlag := api.QueryString(req, &errs, "only_flagged", 0)
	onlyFlagged := false
	if hasFlag {
		switch strings.ToLower(flaggedRaw) {
		case "1", "true", "t", "yes", "y", "on":
			onlyFlagged = true
		case "0", "false", "f", "no", "n", "off":
		default:
			errs.Add(api.ValidationErrorItem{Type: "bool_parsing", Loc: []any{"query", "only_flagged"}, Input: flaggedRaw,
				Msg: "Input should be a valid boolean, unable to interpret input"})
		}
	}
	limit := api.QueryInt(req, &errs, "limit", 20, api.I64(1), api.I64(50))
	if errs.Write(w) {
		return
	}
	ctx := req.Context()
	db := s.store.Pool()
	cond := ""
	if onlyFlagged {
		// Chỉ phiên có lượt vướng Guardrail (bị chặn hoặc phải tự sửa); gần như lượt nào cũng gọi tool nên tool không phải "cờ".
		cond = ` WHERE EXISTS (SELECT 1 FROM chat_messages m WHERE m.session_id = s.id AND m.role = 'assistant' AND (
			m.trace->'guardrail'->>'passed' = 'false' OR m.trace->'guardrail'->>'retried' = 'true'))`
	}
	rows, err := db.Query(ctx, `SELECT s.id, s.stage, s.slots, s.updated_at, c.name, c.phone FROM chat_sessions s
		LEFT JOIN customers c ON s.customer_id = c.id`+cond+` ORDER BY s.updated_at DESC LIMIT $1`, limit)
	if err != nil {
		s.internalError(w, "traces", err)
		return
	}
	type sess struct {
		id, stage   string
		slots       []byte
		updated     *time.Time
		name, phone *string
	}
	var list []sess
	for rows.Next() {
		var x sess
		if err := rows.Scan(&x.id, &x.stage, &x.slots, &x.updated, &x.name, &x.phone); err != nil {
			rows.Close()
			s.internalError(w, "traces sessions scan", err)
			return
		}
		list = append(list, x)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		s.internalError(w, "traces sessions rows", err)
		return
	}
	rows.Close()
	ids := make([]string, len(list))
	for i, x := range list {
		ids[i] = x.id
	}
	msgsBy := map[string][]sessions.Message{}
	if len(ids) > 0 {
		mrows, err := db.Query(ctx, `SELECT m.id, m.session_id, m.role, m.content, m.trace, m.created_at FROM chat_messages m
			JOIN (SELECT id, row_number() OVER (PARTITION BY session_id ORDER BY id DESC) AS rn FROM chat_messages
			WHERE session_id = ANY($1)) r ON m.id = r.id WHERE r.rn <= 60 ORDER BY m.id ASC`, ids)
		if err != nil {
			s.internalError(w, "traces messages", err)
			return
		}
		for mrows.Next() {
			var m sessions.Message
			var trace []byte
			if err := mrows.Scan(&m.ID, &m.SessionID, &m.Role, &m.Content, &trace, &m.CreatedAt); err != nil {
				mrows.Close()
				s.internalError(w, "traces messages scan", err)
				return
			}
			m.Trace = store.DecodeObject(trace)
			msgsBy[m.SessionID] = append(msgsBy[m.SessionID], m)
		}
		if err := mrows.Err(); err != nil {
			mrows.Close()
			s.internalError(w, "traces messages rows", err)
			return
		}
		mrows.Close()
	}
	out := []any{}
	for _, x := range list {
		var turns []map[string]any
		var toolTotal, retried, blocked int
		var pending map[string]any
		for _, m := range msgsBy[x.id] {
			ser := sessions.SerializeMessage(m)
			if ser["role"] == "user" {
				pending = ser
				pending["turn_id"] = m.Trace["turn_id"]
				continue
			}
			tools, _ := ser["tools"].([]any)
			toolTotal += len(tools)
			var guardOut any
			if g, ok := ser["guardrail"].(map[string]any); ok {
				if passed, has := g["passed"]; has && !store.Truthy(passed) {
					blocked++
				} else if store.Truthy(g["retried"]) {
					retried++
				}
				guardOut = guardrailOut(g)
			}
			turnID := ""
			if store.Truthy(m.Trace["turn_id"]) {
				turnID = business.PyStr(m.Trace["turn_id"])
			} else if pending != nil && store.Truthy(pending["turn_id"]) {
				turnID = business.PyStr(pending["turn_id"])
			}
			var tid, userText, imgRef, imgURL any = nil, "", nil, nil
			if turnID != "" {
				tid = turnID
			}
			if pending != nil {
				if store.Truthy(pending["text"]) {
					userText = business.PyStr(pending["text"])
				}
				imgRef, imgURL = pending["image_ref"], pending["image_url"]
			}
			chips := make([]any, len(tools))
			for i, tc := range tools {
				tm := tc.(map[string]any)
				chips[i] = map[string]any{"name": tm["name"], "status": tm["status"], "summary": tm["summary"]}
			}
			turns = append(turns, map[string]any{"turn_id": tid, "user_text": userText, "image_ref": imgRef, "image_url": imgURL,
				"assistant_text": ser["text"], "tools": chips, "guardrail": guardOut, "artifacts": ser["artifacts"],
				"latency_ms": ser["latency_ms"], "model": m.Trace["model"], "created_at": ser["created_at"]})
			pending = nil
		}
		if onlyFlagged && retried == 0 && blocked == 0 {
			continue
		}
		rev := make([]any, len(turns))
		for i := range turns {
			rev[i] = turns[len(turns)-1-i]
		}
		updated := business.PyISOTime(time.Now())
		if x.updated != nil {
			updated = store.PyISO(*x.updated)
		}
		out = append(out, map[string]any{"session_id": x.id, "customer_name": x.name, "customer_phone": x.phone,
			"stage": orStr(x.stage, "consult"), "slots": store.DecodeObject(x.slots), "turn_count": len(turns),
			"tool_call_count": toolTotal, "retried_count": retried, "blocked_count": blocked, "updated_at": updated, "turns": rev})
	}
	api.WriteJSON(w, 200, map[string]any{"items": out, "total": len(out)})
}

// guardrailOut giữ đúng các trường của GuardrailOut (passed, violations, retried).
func guardrailOut(g map[string]any) map[string]any {
	violations := g["violations"]
	if violations == nil {
		violations = []any{}
	}
	return map[string]any{"passed": g["passed"], "violations": violations, "retried": store.Truthy(g["retried"])}
}

var assistantFields = []api.Field{{Name: "question", Kind: api.KindStr, Required: true, MinLen: 1, MaxLen: 500}}

// AdminAssistant port POST /api/admin/assistant.
//
//encore:api public raw method=POST path=/api/admin/assistant
func (s *Service) AdminAssistant(w http.ResponseWriter, req *http.Request) {
	if s.requireOwner(w, req) == nil {
		return
	}
	body, ok := api.ReadJSONBody(w, req, jsonBodyLimit, assistantFields)
	if !ok {
		return
	}
	question := body.StrOr("question", "")
	now := time.Now().UTC()
	q := analytics.Parse(question, now)
	ctx := req.Context()
	db := s.store.Pool()
	var orders []analytics.Order
	if windows := analytics.Windows(q, now); len(windows) > 0 {
		var conds []string
		var args []any
		for _, win := range windows {
			args = append(args, win[0], win[1])
			conds = append(conds, fmt.Sprintf("(created_at >= $%d AND created_at < $%d)", len(args)-1, len(args)))
		}
		needItems := analytics.NeedsItems(q)
		cols := "created_at, payment_status, order_status, total, discount"
		if needItems {
			cols += ", items"
		}
		paidOnly := "payment_status = 'paid' AND "
		if q.ByPaymentStatus {
			// Cần cả đơn chờ thanh toán/chờ rà soát để tách bảng; doanh thu vẫn chỉ tính đơn paid (analytics.revenueOrder).
			paidOnly = ""
		}
		rows, err := db.Query(ctx, "SELECT "+cols+` FROM orders
			WHERE `+paidOnly+`order_status NOT IN ('cancelled','refund_approved') AND (`+strings.Join(conds, " OR ")+`)`, args...)
		if err != nil {
			s.internalError(w, "assistant orders", err)
			return
		}
		for rows.Next() {
			var o analytics.Order
			if needItems {
				var items []byte
				if err := rows.Scan(&o.CreatedAt, &o.PaymentStatus, &o.OrderStatus, &o.Total, &o.Discount, &items); err != nil {
					rows.Close()
					s.internalError(w, "assistant orders scan", err)
					return
				}
				if l, ok := store.DecodeAny(items).([]any); ok {
					o.Items = l
				}
			} else {
				if err := rows.Scan(&o.CreatedAt, &o.PaymentStatus, &o.OrderStatus, &o.Total, &o.Discount); err != nil {
					rows.Close()
					s.internalError(w, "assistant orders scan", err)
					return
				}
			}
			orders = append(orders, o)
		}
		if err := rows.Err(); err != nil {
			rows.Close()
			s.internalError(w, "assistant orders rows", err)
			return
		}
		rows.Close()
	}
	var products []analytics.Product
	if analytics.NeedsStock(q) {
		sql := "SELECT sku, name, stock, price FROM products"
		var args []any
		if q.SKU != "" {
			sql += " WHERE sku = $1"
			args = append(args, q.SKU)
		}
		rows, err := db.Query(ctx, sql, args...)
		if err != nil {
			s.internalError(w, "assistant products", err)
			return
		}
		for rows.Next() {
			var p analytics.Product
			if err := rows.Scan(&p.SKU, &p.Name, &p.Stock, &p.Price); err != nil {
				rows.Close()
				s.internalError(w, "assistant products scan", err)
				return
			}
			products = append(products, p)
		}
		if err := rows.Err(); err != nil {
			rows.Close()
			s.internalError(w, "assistant products rows", err)
			return
		}
		rows.Close()
	}
	a := analytics.AnswerQuery(q, orders, products, now)
	raw, _ := json.Marshal(a)
	out := store.DecodeObject(raw)
	out["question"] = business.PyStrip(question)
	api.WriteJSON(w, 200, out)
}
