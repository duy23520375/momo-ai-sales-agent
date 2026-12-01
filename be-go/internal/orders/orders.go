// Package orders port be/app/services/order_core.py::create_order_in_session và
// approval_core.find_draft_discount: khóa sản phẩm theo SKU, trừ tồn nguyên tử, upsert khách,
// sinh mã DH-xxxx và gợi ý sản phẩm thay thế/phụ kiện.
package orders

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"strings"

	"github.com/jackc/pgx/v5"

	"techdesk.local/be-go/internal/business"
	"techdesk.local/be-go/internal/store"
)

var (
	replacementRels = []string{"REPLACES", "RELATED"}
	crossSellRels   = []string{"ACCESSORY_OF", "COMPATIBLE_WITH"}
	errorPriority   = map[string]int{"UNKNOWN_SKU": 1, "OUT_OF_STOCK": 2, "INSUFFICIENT_STOCK": 3,
		"INSTALLMENT_NOT_ELIGIBLE": 4, "INVALID_ORDER": 5}
)

// ConfirmationRequired là kết quả khi chưa có xác nhận của khách.
func ConfirmationRequired() map[string]any {
	return business.ToolError("CONFIRMATION_REQUIRED", "Cần xác nhận từ khách hàng ở một lượt riêng trước khi chốt đơn. "+
		"Hãy gọi calculate_quote cho đúng sản phẩm, số lượng (và kỳ hạn trả góp nếu có), "+
		"sau đó tóm tắt đầy đủ sản phẩm, số lượng, tổng tiền, họ tên, số điện thoại, địa chỉ "+
		"và phương thức thanh toán để khách xác nhận ở lượt kế tiếp rồi mới gọi lại với "+
		"confirmed_by_user=True.")
}

func accountProtected() map[string]any {
	return business.ToolError("ACCOUNT_PROTECTED", "Số điện thoại này thuộc tài khoản TechDesk đã đặt mật khẩu. "+
		"Anh/chị vui lòng đăng nhập đúng tài khoản đó (hoặc dùng số điện thoại nhận hàng khác) "+
		"trước khi chốt đơn để bảo mật lịch sử đơn hàng nhé.")
}

// QuoteChanged là kết quả khi giá/chiết khấu đã đổi so với lúc khách xác nhận.
func QuoteChanged() map[string]any {
	return business.ToolError("QUOTE_CHANGED", "Giá hoặc chiết khấu của đơn đã thay đổi. Hãy báo giá lại, tóm tắt số tiền mới "+
		"và chờ khách xác nhận ở lượt tiếp theo trước khi tạo đơn.")
}

// FindDraftDiscount port find_draft_discount: phiếu b2b_discount mới nhất của đúng phiên + giỏ.
func FindDraftDiscount(ctx context.Context, db store.Querier, sessionID string, items []map[string]any, lock bool) (*store.Ticket, error) {
	basket := business.DiscountItemsKey(items)
	if sessionID == "" || basket == nil {
		return nil, nil
	}
	raw, _ := json.Marshal(basket)
	sql := "SELECT " + store.TicketColumns + ` FROM tickets WHERE kind = 'approval'
		AND payload->>'approval_kind' = 'b2b_discount' AND payload->>'draft_session_id' = $1
		AND payload->'draft_items' = $2::jsonb ORDER BY id DESC LIMIT 1`
	if lock {
		sql += " FOR UPDATE"
	}
	t, err := store.ScanTicket(db.QueryRow(ctx, sql, sessionID, string(raw)))
	if err != nil || t == nil || t.OrderCode != nil || t.Status == "rejected" {
		return nil, err
	}
	if ApprovedDraftPct(t) != nil {
		return t, nil
	}
	if lock && business.AwaitingApprovalStatuses[t.Status] {
		return t, nil
	}
	return nil, nil
}

// ApprovedDraftPct port _approved_draft_pct.
func ApprovedDraftPct(t *store.Ticket) *int64 {
	n, ok := business.StrictInt(t.Payload["approved_discount_pct"])
	if t.Status == "approved" && ok && n >= 1 && n <= 50 {
		return &n
	}
	return nil
}

// LoadApprovedDiscountContext port load_approved_discount_context: [(AP-code, pct)].
func LoadApprovedDiscountContext(ctx context.Context, db store.Querier, sessionID string) ([][2]any, error) {
	tickets, err := store.CollectTickets(db.Query(ctx, "SELECT "+store.TicketColumns+` FROM tickets
		WHERE kind = 'approval' AND payload->>'approval_kind' = 'b2b_discount' AND payload->>'draft_session_id' = $1
		ORDER BY id DESC LIMIT 20`, sessionID))
	if err != nil {
		return nil, err
	}
	var out [][2]any
	seen := map[string]bool{}
	for _, t := range tickets {
		basket, ok := t.Payload["draft_items"].(map[string]any)
		if !ok || len(basket) == 0 {
			continue
		}
		key, _ := json.Marshal(basket) // map → khóa đã sắp xếp
		if seen[string(key)] {
			continue
		}
		seen[string(key)] = true
		if t.OrderCode != nil {
			continue
		}
		if pct := ApprovedDraftPct(t); pct != nil {
			out = append(out, [2]any{t.Code, *pct})
		}
	}
	return out, nil
}

// AggregateItems port aggregate_order_items; lỗi khi item sai.
func AggregateItems(items []map[string]any) ([]map[string]any, error) {
	totals := map[string]int64{}
	var order []string
	for _, raw := range items {
		sku := strings.ToUpper(business.PyStrip(business.PyStr(valueOr(raw["sku"], ""))))
		qty, ok := business.StrictInt(raw["qty"])
		if !ok || sku == "" || qty <= 0 || qty > business.MaxLineQty || totals[sku] > business.MaxLineQty-qty {
			return nil, fmt.Errorf("INVALID_ITEM:%s", sku)
		}
		if _, seen := totals[sku]; !seen {
			order = append(order, sku)
		}
		totals[sku] += qty
	}
	out := make([]map[string]any, len(order))
	for i, sku := range order {
		out[i] = map[string]any{"sku": sku, "qty": totals[sku]}
	}
	return out, nil
}

func valueOr(v, def any) any {
	if v == nil {
		return def
	}
	return v
}

// Input là tham số tạo đơn.
type Input struct {
	Name, Phone, Address, PaymentMethod string
	Items                               []map[string]any
	InstallmentMonths                   *int64
	ConfirmedByUser                     bool
	AuthenticatedCustomerID             *int64
	ChatSessionID                       string
	ConfirmedQuoteTotal                 *int64
	ConfirmedQuoteApprovalCode          string
}

type rollback struct {
	payload     map[string]any
	problemSKUs []string
}

func (r *rollback) Error() string { return "order rollback" }

type earlyReturn struct{ payload map[string]any }

func (e *earlyReturn) Error() string { return "early return" }

// Create port create_order_in_session.
func Create(ctx context.Context, pool interface {
	store.TxStarter
	store.Querier
}, bank business.ShopBank, in Input) (map[string]any, error) {
	if !in.ConfirmedByUser {
		return ConfirmationRequired(), nil
	}
	name, rawPhone, address := business.PyStrip(in.Name), business.PyStrip(in.Phone), business.PyStrip(in.Address)
	if name == "" || rawPhone == "" || address == "" {
		return business.ToolError("MISSING_CUSTOMER_INFO", "Thiếu thông tin họ tên, số điện thoại hoặc địa chỉ giao hàng."), nil
	}
	phone := business.NormalizeVNPhone(rawPhone)
	if phone == "" {
		return business.ToolError("INVALID_PHONE", "Số điện thoại chưa đúng định dạng 10 số Việt Nam (vd 0901234567)."), nil
	}
	method := business.NormalizePaymentMethod(in.PaymentMethod)
	if method == "" {
		return business.ToolError("INVALID_PAYMENT_METHOD", "Phương thức thanh toán chưa hỗ trợ (chọn vietqr, installment hoặc cod)."), nil
	}
	var months *int64
	if method == "installment" {
		months = in.InstallmentMonths
		if months == nil || !business.ValidInstallmentMonths[*months] {
			return business.ToolError("INSTALLMENT_NOT_ELIGIBLE", "Thanh toán trả góp 0% cần chọn kỳ hạn 3 hoặc 6 tháng."), nil
		}
	}
	items, err := AggregateItems(in.Items)
	if err != nil {
		return business.ToolError("INVALID_ITEMS", "Danh sách sản phẩm chưa hợp lệ (cần mã SKU và số lượng nguyên dương)."), nil
	}
	if len(items) == 0 {
		return business.ToolError("INVALID_ITEMS", "Đơn hàng phải có ít nhất 1 sản phẩm."), nil
	}
	skus := make([]string, len(items))
	requested := map[string]bool{}
	for i, it := range items {
		skus[i] = it["sku"].(string)
		requested[skus[i]] = true
	}
	sort.Strings(skus)

	var quote business.Quote
	var orderCode, approvalCode, storedName string
	remaining := map[string]int64{}
	var fallbackCats []string
	srcCats := map[string]string{}

	err = pgx.BeginFunc(ctx, pool, func(tx pgx.Tx) error {
		var draft *store.Ticket
		if in.ChatSessionID != "" {
			var err error
			if draft, err = FindDraftDiscount(ctx, tx, in.ChatSessionID, items, true); err != nil {
				return err
			}
		}
		var approval *store.Ticket
		if draft != nil && draft.Status == "approved" {
			approval = draft
		}
		if approval != nil {
			approvalCode = approval.Code
		}
		if approvalCode != in.ConfirmedQuoteApprovalCode || (approval != nil && in.ConfirmedQuoteTotal == nil) {
			return &earlyReturn{QuoteChanged()}
		}
		locked, err := store.CollectProducts(tx.Query(ctx, "SELECT "+store.ProductColumns+
			" FROM products WHERE sku = ANY($1) ORDER BY sku FOR UPDATE", skus))
		if err != nil {
			return err
		}
		bySKU := map[string]store.Product{}
		pmap := map[string]business.ProductLike{}
		for _, p := range locked {
			bySKU[p.SKU] = p
			pmap[p.SKU] = business.ProductLike{SKU: p.SKU, Name: p.Name, Price: p.Price, Stock: p.Stock,
				WholesaleMinQty: p.WholesaleMinQty, WholesaleDiscountPct: p.WholesaleDiscountPct}
		}
		qitems := make([]business.QuoteItem, len(items))
		for i, it := range items {
			qitems[i] = business.QuoteItem{SKU: it["sku"].(string), Qty: it["qty"]}
		}
		var approvedPct *int64
		if approval != nil {
			approvedPct = ApprovedDraftPct(approval)
			if approvedPct == nil {
				n, _ := store.JSONInt(approval.Payload["approved_discount_pct"])
				approvedPct = &n
			}
		}
		quote = business.ComputeQuote(pmap, qitems, months, approvedPct)
		if len(quote.Warnings) > 0 || len(quote.Lines) == 0 {
			code, msg, problems := buildQuoteError(quote.Warnings, bySKU)
			for _, sku := range problems {
				if p, ok := bySKU[sku]; ok {
					srcCats[sku] = p.Category
				}
			}
			set := map[string]bool{}
			for _, c := range srcCats {
				if !set[c] {
					set[c] = true
					fallbackCats = append(fallbackCats, c)
				}
			}
			sort.Strings(fallbackCats)
			return &rollback{payload: map[string]any{"ok": false, "error": code, "message": msg, "warnings": quote.Warnings},
				problemSKUs: problems}
		}
		if in.ConfirmedQuoteTotal != nil && quote.Total != *in.ConfirmedQuoteTotal {
			return &earlyReturn{QuoteChanged()}
		}
		for _, line := range quote.Lines {
			if _, err := tx.Exec(ctx, "UPDATE products SET stock = stock - $2 WHERE sku = $1", line.SKU, line.Qty); err != nil {
				return err
			}
			remaining[line.SKU] = bySKU[line.SKU].Stock - line.Qty
		}
		ctype := "retail"
		if quote.Discount > 0 {
			ctype = "b2b"
		}
		canLink := "customers.password_hash IS NULL"
		args := []any{name, phone, ctype}
		if in.AuthenticatedCustomerID != nil {
			canLink = "(customers.password_hash IS NULL OR customers.id = $4)"
			args = append(args, *in.AuthenticatedCustomerID)
		}
		typeSet := ""
		if ctype == "b2b" {
			typeSet = ", customer_type = CASE WHEN customers.password_hash IS NULL THEN 'b2b' ELSE customers.customer_type END"
		}
		var customerID int64
		err = tx.QueryRow(ctx, `INSERT INTO customers (name, phone, customer_type, profile) VALUES ($1, $2, $3, '{}'::jsonb)
			ON CONFLICT (phone) DO UPDATE SET name = CASE WHEN customers.name = '`+business.DefaultCustomerName+`'
			AND customers.password_hash IS NULL THEN excluded.name ELSE customers.name END`+typeSet+`
			WHERE `+canLink+` RETURNING id, name`, args...).Scan(&customerID, &storedName)
		if errors.Is(err, pgx.ErrNoRows) {
			return &rollback{payload: accountProtected()}
		}
		if err != nil {
			return err
		}
		linesJSON, _ := json.Marshal(quote.Lines)
		var instMonths *int64
		if quote.Installment != nil {
			instMonths = months
		}
		var orderID int64
		if err := tx.QueryRow(ctx, `INSERT INTO orders (order_code, customer_id, items, subtotal, discount, total,
			payment_method, installment_months, payment_status, order_status, shipping_address)
			VALUES ('PENDING-' || substr(md5(random()::text), 1, 16), $1, $2::jsonb, $3, $4, $5, $6, $7, 'pending', 'created', $8)
			RETURNING id`, customerID, string(linesJSON), quote.Subtotal, quote.Discount, quote.Total, method, instMonths, address,
		).Scan(&orderID); err != nil {
			return err
		}
		orderCode = business.FormatCode("DH", orderID)
		if _, err := tx.Exec(ctx, "UPDATE orders SET order_code = $2 WHERE id = $1", orderID, orderCode); err != nil {
			return err
		}
		if draft != nil {
			draft.OrderCode = &orderCode
			if _, err := tx.Exec(ctx, "UPDATE tickets SET order_code = $2 WHERE id = $1", draft.ID, orderCode); err != nil {
				return err
			}
		}
		return nil
	})
	var early *earlyReturn
	var rb *rollback
	switch {
	case errors.As(err, &early):
		return early.payload, nil
	case errors.As(err, &rb):
		alts, aerr := FindRelatedProducts(ctx, pool, rb.problemSKUs, requested, replacementRels, fallbackCats, srcCats, true, true, 3)
		if aerr != nil {
			return nil, aerr
		}
		if len(alts) > 0 {
			rb.payload["related"] = alts
		}
		return rb.payload, nil
	case err != nil:
		return nil, err
	}

	accessories, aerr := FindRelatedProducts(ctx, pool, skus, requested, crossSellRels, nil, nil, false, true, 2)
	if aerr != nil {
		accessories = []map[string]any{}
	}
	var vietqrURL any
	var artifact map[string]any
	if method != "cod" {
		artifact = bank.PaymentQRArtifact(quote.Total, orderCode)
		if u, _ := artifact["url"].(string); u != "" {
			vietqrURL = u
		}
	}
	var inst any
	if quote.Installment != nil {
		inst = quote.Installment
	}
	result := map[string]any{
		"ok": true, "order_code": orderCode, "customer_name": storedName, "phone": phone, "shipping_address": address,
		"items": quote.Lines, "subtotal": quote.Subtotal, "discount": quote.Discount, "total": quote.Total,
		"amount": quote.Total, "payment_method": method, "installment": inst, "payment_status": "pending",
		"order_status": "created", "remaining_stock": remaining, "vietqr_url": vietqrURL, "related": accessories,
	}
	if artifact != nil {
		result["artifact"] = artifact
	}
	if approvalCode != "" {
		result["approval_code"] = approvalCode
	}
	return result, nil
}

func buildQuoteError(warnings []string, bySKU map[string]store.Product) (string, string, []string) {
	var problems, details, codes []string
	for _, w := range warnings {
		parts := strings.Split(w, ":")
		tag, sku := parts[0], ""
		if len(parts) > 1 {
			sku = parts[1]
		}
		label := func() string {
			if p, ok := bySKU[sku]; ok {
				return fmt.Sprintf("%s (%s)", p.Name, sku)
			}
			return sku
		}
		switch tag {
		case "UNKNOWN_SKU":
			codes = append(codes, tag)
			details = append(details, fmt.Sprintf("Mã sản phẩm %s không tồn tại trong hệ thống", sku))
		case "OUT_OF_STOCK":
			codes = append(codes, tag)
			problems = append(problems, sku)
			details = append(details, label()+" hiện đã hết hàng")
		case "INSUFFICIENT_STOCK":
			codes = append(codes, tag)
			problems = append(problems, sku)
			avail := int64(0)
			if p, ok := bySKU[sku]; ok {
				avail = p.Stock
			}
			details = append(details, fmt.Sprintf("%s chỉ còn %d sản phẩm trong kho", label(), avail))
		case "INSTALLMENT_NOT_ELIGIBLE":
			codes = append(codes, tag)
			details = append(details, fmt.Sprintf("Trả góp 0%% chỉ áp dụng cho đơn từ %sđ với kỳ hạn 3 hoặc 6 tháng",
				business.FormatVND(business.InstallmentMinTotal)))
		default:
			codes = append(codes, "INVALID_ORDER")
			details = append(details, w)
		}
	}
	code := "INVALID_ORDER"
	best := 1000
	for _, c := range codes {
		p, ok := errorPriority[c]
		if !ok {
			p = 99
		}
		if p < best {
			best, code = p, c
		}
	}
	msg := "Không thể tạo đơn hàng do lỗi dữ liệu."
	if len(details) > 0 {
		msg = strings.Join(details, "; ") + "."
	}
	if problems == nil {
		problems = []string{}
	}
	return code, msg, problems
}

// FindRelatedProducts port _find_related_products.
func FindRelatedProducts(ctx context.Context, db store.Querier, sourceSKUs []string, exclude map[string]bool,
	allowedRels []string, fallbackCats []string, srcCats map[string]string, sameCategoryForRelated, onlyInStock bool,
	limit int) ([]map[string]any, error) {
	related := []map[string]any{}
	seen := map[string]bool{}
	for k := range exclude {
		seen[k] = true
	}
	allowedCat := map[string]bool{}
	for _, c := range fallbackCats {
		allowedCat[c] = true
	}
	if len(sourceSKUs) > 0 {
		sql := "SELECT src_id, rel, dst_id FROM kb_edges WHERE src_type = 'product' AND src_id = ANY($1) AND dst_type = 'product'"
		args := []any{sourceSKUs}
		if len(allowedRels) > 0 {
			sql += " AND rel = ANY($2)"
			args = append(args, allowedRels)
		}
		rows, err := db.Query(ctx, sql+" ORDER BY id", args...)
		if err != nil {
			return nil, err
		}
		type edge struct{ src, rel, dst string }
		var edges []edge
		for rows.Next() {
			var e edge
			if err := rows.Scan(&e.src, &e.rel, &e.dst); err != nil {
				rows.Close()
				return nil, err
			}
			edges = append(edges, e)
		}
		if err := rows.Err(); err != nil {
			rows.Close()
			return nil, err
		}
		rows.Close()
		if len(allowedRels) > 0 {
			rank := map[string]int{}
			for i, r := range allowedRels {
				rank[r] = i
			}
			sort.SliceStable(edges, func(i, j int) bool {
				ri, rj := rankOf(rank, edges[i].rel), rankOf(rank, edges[j].rel)
				if ri != rj {
					return ri < rj
				}
				if edges[i].dst != edges[j].dst {
					return edges[i].dst < edges[j].dst
				}
				return edges[i].src < edges[j].src
			})
		}
		var cand []edge
		var dsts []string
		dstSeen := map[string]bool{}
		for _, e := range edges {
			if seen[e.dst] {
				continue
			}
			cand = append(cand, e)
			if !dstSeen[e.dst] {
				dstSeen[e.dst] = true
				dsts = append(dsts, e.dst)
			}
		}
		if len(dsts) > 0 {
			sql := "SELECT " + store.ProductColumns + " FROM products WHERE sku = ANY($1)"
			if onlyInStock {
				sql += " AND stock > 0"
			}
			prods, err := store.CollectProducts(db.Query(ctx, sql, dsts))
			if err != nil {
				return nil, err
			}
			by := map[string]store.Product{}
			for _, p := range prods {
				by[p.SKU] = p
			}
			for _, e := range cand {
				p, ok := by[e.dst]
				if !ok || seen[p.SKU] {
					continue
				}
				if sameCategoryForRelated && e.rel == "RELATED" {
					if want, ok := srcCats[e.src]; ok {
						if p.Category != want {
							continue
						}
					} else if len(allowedCat) > 0 && !allowedCat[p.Category] {
						continue
					}
				}
				seen[p.SKU] = true
				related = append(related, map[string]any{"sku": p.SKU, "name": p.Name, "price": p.Price, "stock": p.Stock})
				if len(related) >= limit {
					break
				}
			}
		}
	}
	if len(related) < limit && len(fallbackCats) > 0 {
		seenList := []string{}
		for k := range seen {
			seenList = append(seenList, k)
		}
		sql := "SELECT " + store.ProductColumns + " FROM products WHERE category = ANY($1) AND NOT (sku = ANY($2))"
		if onlyInStock {
			sql += " AND stock > 0"
		}
		prods, err := store.CollectProducts(db.Query(ctx, sql+" ORDER BY sku LIMIT $3", fallbackCats, seenList, limit-len(related)))
		if err != nil {
			return nil, err
		}
		for _, p := range prods {
			if !seen[p.SKU] {
				seen[p.SKU] = true
				related = append(related, map[string]any{"sku": p.SKU, "name": p.Name, "price": p.Price, "stock": p.Stock})
			}
		}
	}
	return related, nil
}

func rankOf(rank map[string]int, rel string) int {
	if r, ok := rank[rel]; ok {
		return r
	}
	return 99
}
