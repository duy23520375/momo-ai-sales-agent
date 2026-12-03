package agent

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"techdesk.local/be/internal/business"
	"techdesk.local/be/internal/orders"
	"techdesk.local/be/internal/payments"
	"techdesk.local/be/internal/retrieval"
	"techdesk.local/be/internal/store"
	"techdesk.local/be/internal/upload"
)

// Deps là các phụ thuộc runtime của tool.
type Deps struct {
	Pool        *pgxpool.Pool
	Embed       retrieval.QueryEmbedder
	Uploads     *upload.Store
	Bank        business.ShopBank
	Receipt     payments.ReceiptSettings
	LiveMode    bool
	AllowSim    bool
	ReceiptOCR  func(ctx context.Context, imageRef, dataURL string) payments.Extraction
	DefaultName string
	// TokenMatches đối chiếu password_tag của token với hash hiện tại (auth.Signer).
	TokenMatches func(tag, hash string) bool
}

// ToolConfig là "configurable" mà bộ điều phối truyền cho tool (danh tính do server xác minh).
type ToolConfig struct {
	CustomerID                 *int64
	SessionUserPhones          []string
	ChatSessionID              string
	VerifiedOrderCodes         []string
	DiscountDraftItems         []map[string]any
	ConfirmedQuoteTotal        *int64
	ConfirmedQuoteApprovalCode string
}

// ToolFunc là chữ ký chung của 9 tool.
type ToolFunc func(ctx context.Context, d *Deps, args map[string]any, cfg ToolConfig) map[string]any

// Tools là bảng tool theo tên (thứ tự khai báo như ALL_TOOLS).
var Tools = map[string]ToolFunc{
	"search_products":         toolSearchProducts,
	"search_faq":              toolSearchFAQ,
	"save_customer_profile":   toolSaveCustomerProfile,
	"calculate_quote":         toolCalculateQuote,
	"create_order_with_qr":    toolCreateOrder,
	"verify_payment_receipt":  toolVerifyPaymentReceipt,
	"verify_and_lookup_order": toolVerifyAndLookupOrder,
	"upsert_support_ticket":   toolUpsertSupportTicket,
	"request_owner_approval":  toolRequestOwnerApproval,
}

// ToolOrder là thứ tự tool khi khai báo cho LLM.
var ToolOrder = []string{"search_products", "search_faq", "save_customer_profile", "calculate_quote",
	"create_order_with_qr", "verify_payment_receipt", "verify_and_lookup_order", "upsert_support_ticket",
	"request_owner_approval"}

func errResult(code, msg string) map[string]any { return business.ToolError(code, msg) }

// argError mô phỏng lỗi ValidationError của LangChain khi tham số tool sai kiểu.
type argError struct{ msg string }

func (e *argError) Error() string { return e.msg }

func optStr(args map[string]any, key string) (*string, error) {
	v, ok := args[key]
	if !ok || v == nil {
		return nil, nil
	}
	s, ok := v.(string)
	if !ok {
		return nil, &argError{fmt.Sprintf("1 validation error for %s\n  Input should be a valid string", key)}
	}
	return &s, nil
}

func reqStr(args map[string]any, key string) (string, error) {
	s, err := optStr(args, key)
	if err != nil {
		return "", err
	}
	if s == nil {
		return "", &argError{fmt.Sprintf("1 validation error for %s\n  Field required", key)}
	}
	return *s, nil
}

func optInt(args map[string]any, key string) (*int64, error) {
	v, ok := args[key]
	if !ok || v == nil {
		return nil, nil
	}
	if b, isBool := v.(bool); isBool {
		n := int64(0)
		if b {
			n = 1
		}
		return &n, nil
	}
	n, ok := business.PyInt(v)
	if !ok {
		return nil, &argError{fmt.Sprintf("1 validation error for %s\n  Input should be a valid integer", key)}
	}
	return &n, nil
}

// quoteItems kiểm list[QuoteItem] (sku str, qty int > 0) như Pydantic.
func quoteItems(args map[string]any) ([]map[string]any, error) {
	raw, ok := args["items"].([]any)
	if !ok {
		return nil, &argError{"1 validation error for items\n  Input should be a valid list"}
	}
	out := make([]map[string]any, 0, len(raw))
	for _, it := range raw {
		m, ok := it.(map[string]any)
		if !ok {
			return nil, &argError{"validation error for QuoteItem\n  Input should be a valid dictionary"}
		}
		sku, ok := m["sku"].(string)
		if !ok {
			return nil, &argError{"validation error for QuoteItem.sku\n  Input should be a valid string"}
		}
		q, err := optInt(m, "qty")
		if err != nil || q == nil {
			return nil, &argError{"validation error for QuoteItem.qty\n  Input should be a valid integer"}
		}
		if *q <= 0 {
			return nil, &argError{"validation error for QuoteItem.qty\n  Input should be greater than 0"}
		}
		out = append(out, map[string]any{"sku": sku, "qty": *q})
	}
	return out, nil
}

func wrapArgErr(err error) map[string]any {
	return map[string]any{"ok": false, "error": err.Error()}
}

// ---- search_products / search_faq ----

func toolSearchProducts(ctx context.Context, d *Deps, args map[string]any, _ ToolConfig) map[string]any {
	query, err := reqStr(args, "query")
	if err != nil {
		return wrapArgErr(err)
	}
	category, err := optStr(args, "category")
	if err != nil {
		return wrapArgErr(err)
	}
	maxPrice, err := optInt(args, "max_price")
	if err != nil {
		return wrapArgErr(err)
	}
	items, err := retrieval.SearchProducts(ctx, d.Pool, d.Embed, query, derefS(category), maxPrice, 5)
	if err != nil {
		return errResult("DB_ERROR", "Không thể tra cứu sản phẩm lúc này, anh/chị vui lòng thử lại sau ạ.")
	}
	arts := make([]any, len(items))
	for i, it := range items {
		arts[i] = map[string]any{"sku": it.SKU, "name": it.Name, "price": it.Price, "stock": it.Stock,
			"image_url": it.ImageURL, "related": it.Related}
	}
	return map[string]any{"ok": true, "items": items, "artifact": map[string]any{"type": "products", "items": arts}}
}

func toolSearchFAQ(ctx context.Context, d *Deps, args map[string]any, _ ToolConfig) map[string]any {
	query, err := reqStr(args, "query")
	if err != nil {
		return wrapArgErr(err)
	}
	items, err := retrieval.SearchFAQs(ctx, d.Pool, d.Embed, query, 3)
	if err != nil {
		return errResult("DB_ERROR", "Không thể tra cứu chính sách lúc này, anh/chị vui lòng thử lại sau ạ.")
	}
	if items == nil {
		items = []retrieval.FAQHit{}
	}
	return map[string]any{"ok": true, "items": items}
}

func derefS(p *string) string {
	if p == nil {
		return ""
	}
	return *p
}

// ---- save_customer_profile ----

func toolSaveCustomerProfile(ctx context.Context, d *Deps, args map[string]any, cfg ToolConfig) map[string]any {
	in := business.CustomerInput{}
	var err error
	for key, dst := range map[string]**string{"name": &in.Name, "phone": &in.Phone, "device": &in.Device,
		"customer_type": &in.CustomerType, "email": &in.Email, "company": &in.Company, "tax_id": &in.TaxID,
		"address": &in.Address, "notes": &in.Notes} {
		if *dst, err = optStr(args, key); err != nil {
			return wrapArgErr(err)
		}
	}
	if b, err := optInt(args, "budget"); err != nil {
		return wrapArgErr(err)
	} else if b != nil {
		in.Budget = *b
	}
	inChat := strings.TrimSpace(cfg.ChatSessionID) != ""
	if business.CleanOptStr(in.Phone, 500, false) == "" && cfg.CustomerID != nil && d.Pool != nil {
		// Khách đã đăng nhập: dùng SĐT của chính tài khoản thay vì hỏi lại.
		var own string
		if err := d.Pool.QueryRow(ctx, "SELECT phone FROM customers WHERE id = $1", *cfg.CustomerID).Scan(&own); err == nil && own != "" {
			in.Phone = &own
		}
	}
	if business.CleanOptStr(in.Phone, 500, false) == "" {
		// Chưa có SĐT: vẫn ghi nhận thông tin khách vừa khai (vd tên công ty/MST) vào phiên chat, gộp vào hồ sơ khi có SĐT.
		if inChat {
			fields, errOut := business.PrepareCustomerFields(in)
			if errOut != nil {
				return errOut
			}
			if patch := slotsFromUpsert(fields); len(patch) > 0 {
				return map[string]any{"ok": true, "saved_to": "session", "pending_phone": true, "slots_patch": patch,
					"message": "Đã ghi nhận thông tin khách vào phiên chat hiện tại. Cần số điện thoại để lưu vào hồ sơ khách hàng; " +
						"nếu khách muốn lưu hồ sơ/xuất hóa đơn thì xin SĐT."}
			}
		}
	} else if inChat {
		fillFromSlots(&in, loadSessionSlots(ctx, d, cfg.ChatSessionID))
	}
	data, errOut := business.PrepareCustomerUpsert(in)
	if errOut != nil {
		return errOut
	}
	dbErr := errResult("DB_ERROR", "Không thể lưu hồ sơ khách hàng lúc này, anh/chị vui lòng thử lại sau ạ.")
	auth := cfg.CustomerID
	name := data.Name
	if name == "" {
		name = business.DefaultCustomerName
	}
	ctype := data.CustomerType
	if ctype == "" {
		ctype = "retail"
	}
	patch, _ := json.Marshal(data.ProfilePatch)
	var email any
	if data.Email != "" {
		email = data.Email
	}
	args2 := []any{name, data.Phone, email, ctype, string(patch)}
	param := func(v any) string {
		args2 = append(args2, v)
		return fmt.Sprintf("$%d", len(args2))
	}
	var sets []string
	if data.Name != "" {
		if auth != nil {
			sets = append(sets, "name = "+param(data.Name))
		} else {
			sets = append(sets, "name = CASE WHEN customers.name = '"+business.DefaultCustomerName+"' THEN "+param(data.Name)+"::text ELSE customers.name END")
		}
	}
	if data.Email != "" {
		if auth != nil {
			sets = append(sets, "email = excluded.email")
		} else {
			sets = append(sets, "email = coalesce(customers.email, excluded.email)")
		}
	}
	if data.CustomerType != "" && auth != nil {
		sets = append(sets, "customer_type = excluded.customer_type")
	}
	if len(data.ProfilePatch) > 0 {
		if auth != nil {
			sets = append(sets, "profile = customers.profile || excluded.profile")
		} else {
			sets = append(sets, "profile = excluded.profile || customers.profile")
		}
	}
	if len(sets) == 0 {
		sets = append(sets, "phone = customers.phone")
	}
	where := "customers.password_hash IS NULL"
	if auth != nil {
		where = "customers.id = " + param(*auth)
	}
	sql := `INSERT INTO customers (name, phone, email, customer_type, profile) VALUES ($1, $2, $3, $4, $5::jsonb)
		ON CONFLICT (phone) DO UPDATE SET ` + strings.Join(sets, ", ") + ` WHERE ` + where + `
		RETURNING id, name, phone, email, customer_type, profile, (xmax = 0) AS is_new`
	var (
		id                   int64
		rName, rPhone, rType string
		rEmail               *string
		rProfile             []byte
		isNew                bool
		pastCount            int64
		recent               any
	)
	err = pgx.BeginFunc(ctx, d.Pool, func(tx pgx.Tx) error {
		scanErr := tx.QueryRow(ctx, sql, args2...).Scan(&id, &rName, &rPhone, &rEmail, &rType, &rProfile, &isNew)
		if errors.Is(scanErr, pgx.ErrNoRows) {
			return errAccountProtected
		}
		if scanErr != nil {
			return scanErr
		}
		if err := tx.QueryRow(ctx, "SELECT count(id) FROM orders WHERE customer_id = $1", id).Scan(&pastCount); err != nil {
			return err
		}
		if pastCount > 0 {
			o, err := store.ScanOrder(tx.QueryRow(ctx, "SELECT "+store.OrderColumns+" FROM orders WHERE customer_id = $1 ORDER BY id DESC LIMIT 1", id))
			if err != nil {
				return err
			}
			if o != nil {
				recent = map[string]any{"order_code": o.OrderCode, "total": o.Total, "order_status": o.OrderStatus,
					"payment_status": o.PaymentStatus}
			}
		}
		return nil
	})
	if errors.Is(err, errAccountProtected) {
		return errResult("ACCOUNT_PROTECTED", "Số điện thoại này đã có tài khoản TechDesk. Anh/chị đăng nhập tài khoản đó để em dùng "+
			"và cập nhật hồ sơ nhé; trong lúc chưa đăng nhập em vẫn tư vấn bình thường ạ.")
	}
	if err != nil {
		return dbErr
	}
	returning := !isNew
	profile := store.DecodeObject(rProfile)
	if auth == nil && returning {
		// Chưa đăng nhập: chỉ biết SĐT không đủ để đọc hồ sơ cũ (tên, công ty, thiết bị, ngân sách, đơn cũ).
		v := anonymousReturningView(data, rName, rEmail, rType, profile)
		customer := map[string]any{"id": id, "name": v.Name, "phone": rPhone, "email": v.Email,
			"customer_type": v.CustomerType, "profile": v.Profile}
		msg := fmt.Sprintf("SĐT %s đã có hồ sơ khách quen. Phiên chưa đăng nhập nên chỉ ghi nhận thêm thông tin mới; "+
			"không được đọc lại hay suy đoán dữ liệu cũ của hồ sơ.", rPhone)
		out := map[string]any{"ok": true, "returning": true, "customer": customer, "past_order_count": 0,
			"recent_order": nil, "message": msg, "slots_patch": slotsFromUpsert(data)}
		if len(v.Unchanged) > 0 {
			out["unchanged_fields"] = v.Unchanged
			out["message"] = msg + " Các trường " + strings.Join(v.Unchanged, ", ") +
				" đã có giá trị riêng nên KHÔNG bị thay đổi; tuyệt đối không nói với khách là đã cập nhật các trường này, " +
				"hãy mời khách đăng nhập để tự sửa."
		}
		return out
	}
	var outEmail any
	if rEmail != nil {
		outEmail = *rEmail
	}
	customer := map[string]any{"id": id, "name": rName, "phone": rPhone, "email": outEmail, "customer_type": rType, "profile": profile}
	msg := fmt.Sprintf("Đã lưu hồ sơ khách hàng mới %s (%s).", rName, rPhone)
	if returning {
		msg = fmt.Sprintf("Đã nhận diện khách quen %s (%s) và cập nhật hồ sơ.", rName, rPhone)
	}
	return map[string]any{"ok": true, "returning": returning, "customer": customer, "past_order_count": pastCount,
		"recent_order": recent, "message": msg, "slots_patch": slotsFromUpsert(data)}
}

// sameJSON so sánh 2 giá trị hồ sơ theo dạng JSON (số đọc từ DB có thể là float64 hoặc json.Number).
func sameJSON(a, b any) bool {
	ja, errA := json.Marshal(a)
	jb, errB := json.Marshal(b)
	return errA == nil && errB == nil && string(ja) == string(jb)
}

// anonView là phần hồ sơ khách quen được phép trả cho phiên chưa đăng nhập.
type anonView struct {
	Name         string
	Email        any
	CustomerType any
	Profile      map[string]any
	Unchanged    []string // trường khách yêu cầu đổi nhưng hồ sơ giữ giá trị cũ
}

// anonymousReturningView chỉ phản hồi lại thông tin người đang chat vừa cung cấp (và khớp hồ sơ),
// không bao giờ lộ giá trị cũ đã lưu.
func anonymousReturningView(data *business.CustomerUpsert, storedName string, storedEmail *string, storedType string,
	stored map[string]any) anonView {
	v := anonView{Name: business.DefaultCustomerName, Profile: map[string]any{}}
	if data.Name != "" {
		v.Name = data.Name
		if storedName != data.Name && storedName != business.DefaultCustomerName {
			v.Unchanged = append(v.Unchanged, "name")
		}
	}
	if data.Email != "" {
		if storedEmail != nil && *storedEmail == data.Email {
			v.Email = data.Email
		} else if storedEmail != nil {
			v.Unchanged = append(v.Unchanged, "email")
		}
	}
	if data.CustomerType != "" && data.CustomerType == storedType {
		v.CustomerType = data.CustomerType
	}
	keys := make([]string, 0, len(data.ProfilePatch))
	for k := range data.ProfilePatch {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	for _, k := range keys {
		want := data.ProfilePatch[k]
		if old, ok := stored[k]; ok && sameJSON(old, want) {
			v.Profile[k] = want
		} else if ok {
			v.Unchanged = append(v.Unchanged, k)
		}
	}
	return v
}

var errAccountProtected = errors.New("account protected")

// ---- calculate_quote ----

func toolCalculateQuote(ctx context.Context, d *Deps, args map[string]any, cfg ToolConfig) map[string]any {
	items, err := quoteItems(args)
	if err != nil {
		return wrapArgErr(err)
	}
	months, err := optInt(args, "installment_months")
	if err != nil {
		return wrapArgErr(err)
	}
	dbErr := errResult("DB_ERROR", "Không thể tính báo giá lúc này, anh/chị vui lòng thử lại sau ạ.")
	skuSet := map[string]bool{}
	for _, it := range items {
		if s := strings.ToUpper(business.PyStrip(it["sku"].(string))); s != "" {
			skuSet[s] = true
		}
	}
	skus := make([]string, 0, len(skuSet))
	for s := range skuSet {
		skus = append(skus, s)
	}
	sort.Strings(skus)
	pmap := map[string]business.ProductLike{}
	var approved *store.Ticket
	if len(skus) > 0 {
		prods, err := store.CollectProducts(d.Pool.Query(ctx, "SELECT "+store.ProductColumns+" FROM products WHERE sku = ANY($1)", skus))
		if err != nil {
			return dbErr
		}
		for _, p := range prods {
			pmap[strings.ToUpper(p.SKU)] = business.ProductLike{SKU: p.SKU, Name: p.Name, Price: p.Price, Stock: p.Stock,
				WholesaleMinQty: p.WholesaleMinQty, WholesaleDiscountPct: p.WholesaleDiscountPct}
		}
		if cfg.ChatSessionID != "" {
			if approved, err = orders.FindDraftDiscount(ctx, d.Pool, cfg.ChatSessionID, items, false); err != nil {
				return dbErr
			}
		}
	}
	qitems := make([]business.QuoteItem, len(items))
	for i, it := range items {
		qitems[i] = business.QuoteItem{SKU: it["sku"].(string), Qty: it["qty"]}
	}
	var pct *int64
	if approved != nil {
		pct = orders.ApprovedDraftPct(approved)
	}
	quote := business.ComputeQuote(pmap, qitems, months, pct)
	result := quote.AsMap()
	result["ok"] = true
	result["artifact"] = quote.AsMap()
	if approved != nil && len(quote.Warnings) == 0 {
		result["approval_code"] = approved.Code
		result["approved_discount_pct"] = *pct
	}
	return result
}

// ---- create_order_with_qr ----

func toolCreateOrder(ctx context.Context, d *Deps, args map[string]any, cfg ToolConfig) map[string]any {
	name, err := reqStr(args, "name")
	if err != nil {
		return wrapArgErr(err)
	}
	phone, err := reqStr(args, "phone")
	if err != nil {
		return wrapArgErr(err)
	}
	address, err := reqStr(args, "address")
	if err != nil {
		return wrapArgErr(err)
	}
	items, err := quoteItems(args)
	if err != nil {
		return wrapArgErr(err)
	}
	method := "vietqr"
	if m, err := optStr(args, "payment_method"); err != nil {
		return wrapArgErr(err)
	} else if m != nil {
		method = *m
	}
	months, err := optInt(args, "installment_months")
	if err != nil {
		return wrapArgErr(err)
	}
	confirmed, _ := args["confirmed_by_user"].(bool)
	if !confirmed {
		return orders.ConfirmationRequired()
	}
	res, err := orders.Create(ctx, d.Pool, d.Bank, orders.Input{
		Name: name, Phone: phone, Address: address, PaymentMethod: method, Items: items, InstallmentMonths: months,
		ConfirmedByUser: true, AuthenticatedCustomerID: cfg.CustomerID, ChatSessionID: cfg.ChatSessionID,
		ConfirmedQuoteTotal: cfg.ConfirmedQuoteTotal, ConfirmedQuoteApprovalCode: cfg.ConfirmedQuoteApprovalCode,
	})
	if err != nil {
		return errResult("ORDER_CREATION_FAILED", "Hệ thống gặp sự cố tạm thời khi tạo đơn hàng. Vui lòng thử lại sau ít phút ạ.")
	}
	return res
}

// ---- quyền truy cập đơn (order_access.py) ----

func sessionHasOrderArtifact(ctx context.Context, db store.Querier, sessionID, orderCode string) (bool, error) {
	sid := business.PyStrip(sessionID)
	if sid == "" || len([]rune(sid)) > 128 {
		return false, nil
	}
	var found bool
	err := db.QueryRow(ctx, `SELECT EXISTS (
		SELECT 1 FROM chat_messages m,
		LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(m.trace->'artifacts') = 'array'
			THEN m.trace->'artifacts' ELSE '[]'::jsonb END) a
		WHERE m.session_id = $1 AND m.role = 'assistant' AND jsonb_typeof(a) = 'object'
		AND a->>'type' IN ('order', 'qr', 'vietqr') AND upper(coalesce(a->>'order_code', '')) = upper($2))`,
		sid, orderCode).Scan(&found)
	return found, err
}

func authorizeOrderAccess(ctx context.Context, db store.Querier, o *store.Order, orderCode string, phone *string, cfg ToolConfig) (map[string]any, error) {
	if o.CustomerID == nil {
		return nil, nil
	}
	hasPhone := phone != nil && business.PyStrip(*phone) != ""
	if cfg.ChatSessionID == "" && cfg.CustomerID == nil && !hasPhone {
		return nil, nil
	}
	if cfg.CustomerID != nil && *o.CustomerID == *cfg.CustomerID {
		return nil, nil
	}
	code := strings.ToUpper(business.PyStrip(orderCode))
	for _, c := range cfg.VerifiedOrderCodes {
		if strings.ToUpper(business.PyStrip(c)) == code && business.PyStrip(c) != "" {
			return nil, nil
		}
	}
	cands := map[string]bool{}
	if hasPhone {
		if p := business.NormalizeVNPhone(*phone); p != "" {
			cands[p] = true
		}
	}
	for _, p := range cfg.SessionUserPhones {
		if n := business.NormalizeVNPhone(p); n != "" {
			cands[n] = true
		}
	}
	if len(cands) > 0 {
		var ownerPhone *string
		err := db.QueryRow(ctx, "SELECT phone FROM customers WHERE id = $1 LIMIT 1", *o.CustomerID).Scan(&ownerPhone)
		if err != nil && !errors.Is(err, pgx.ErrNoRows) {
			return nil, err
		}
		if ownerPhone != nil && *ownerPhone != "" {
			if p := business.NormalizeVNPhone(*ownerPhone); p != "" && cands[p] {
				return nil, nil
			}
		}
	}
	if cfg.ChatSessionID != "" {
		ok, err := sessionHasOrderArtifact(ctx, db, cfg.ChatSessionID, code)
		if err != nil {
			return nil, err
		}
		if ok {
			return nil, nil
		}
	}
	return errResult("VERIFICATION_FAILED", fmt.Sprintf("Để bảo mật thông tin đơn hàng %s, anh/chị vui lòng cung cấp đúng "+
		"số điện thoại đặt hàng (hoặc đăng nhập đúng tài khoản mua hàng) để em xác thực "+
		"trước khi xử lý biên lai hay yêu cầu duyệt ạ.", code)), nil
}

// ---- verify_payment_receipt ----

func toolVerifyPaymentReceipt(ctx context.Context, d *Deps, args map[string]any, cfg ToolConfig) map[string]any {
	rawCode, err := reqStr(args, "order_code")
	if err != nil {
		return wrapArgErr(err)
	}
	imageRef, err := reqStr(args, "image_ref")
	if err != nil {
		return wrapArgErr(err)
	}
	phone, err := optStr(args, "phone")
	if err != nil {
		return wrapArgErr(err)
	}
	code := business.NormalizeOrderCode(rawCode)
	if code == "" {
		return errResult("INVALID_ORDER_CODE", "Mã đơn hàng chưa đúng định dạng DH-xxxx. Anh/chị kiểm tra lại giúp em ạ.")
	}
	ref := business.PyStrip(imageRef)
	if strings.HasPrefix(ref, "sample:") && !payments.IsFraudDemoSampleReceipt(ref) && d.LiveMode && !d.AllowSim {
		return errResult("SAMPLE_RECEIPT_DISABLED", "Ảnh biên lai mẫu chỉ dùng trên môi trường demo giả lập. "+
			"Anh/chị vui lòng tải lên ảnh chụp biên lai giao dịch thực tế ạ.")
	}
	stored, dataURL, err := d.Uploads.DataURL(ref)
	if err != nil {
		return errResult("IMAGE_NOT_FOUND", "Không tìm thấy ảnh biên lai đính kèm. Anh/chị vui lòng tải lại ảnh ạ.")
	}
	busy := errResult("RECEIPT_VERIFY_ERROR", fmt.Sprintf("Hệ thống đang bận khi đối soát biên lai cho đơn %s. Anh/chị vui lòng thử lại sau ít phút ạ.", code))
	o, err := store.GetOrderByCode(ctx, d.Pool, code)
	if err != nil {
		return busy
	}
	if o == nil {
		return errResult("ORDER_NOT_FOUND", fmt.Sprintf("Không tìm thấy đơn hàng %s trong hệ thống. Anh/chị kiểm tra lại mã đơn giúp em ạ.", code))
	}
	denied, err := authorizeOrderAccess(ctx, d.Pool, o, code, phone, cfg)
	if err != nil {
		return busy
	}
	if denied != nil {
		return denied
	}
	extracted := d.ReceiptOCR(ctx, stored.ImageRef, dataURL)
	res, err := payments.VerifyAndReconcileReceipt(ctx, d.Pool, d.Receipt, code, stored.ImageRef, extracted)
	if err != nil {
		return busy
	}
	return res
}

// ---- verify_and_lookup_order / upsert_support_ticket ----

func verificationFailed() map[string]any {
	return errResult("VERIFICATION_FAILED", "Không tìm thấy đơn hàng hoặc số điện thoại chưa khớp với chủ đơn. "+
		"Anh/chị kiểm tra lại mã đơn và SĐT giúp em ạ.")
}

func verifyOrderOwner(ctx context.Context, db store.Querier, code, phone string) (*store.Order, error) {
	o, err := store.GetOrderByCode(ctx, db, code)
	if err != nil || o == nil || o.CustomerID == nil {
		return nil, err
	}
	var cphone string
	err = db.QueryRow(ctx, "SELECT phone FROM customers WHERE id = $1", *o.CustomerID).Scan(&cphone)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	if business.NormalizeVNPhone(cphone) != phone {
		return nil, nil
	}
	return o, nil
}

func toolVerifyAndLookupOrder(ctx context.Context, d *Deps, args map[string]any, _ ToolConfig) map[string]any {
	rawCode, err := reqStr(args, "order_code")
	if err != nil {
		return wrapArgErr(err)
	}
	rawPhone, err := reqStr(args, "phone")
	if err != nil {
		return wrapArgErr(err)
	}
	in, errOut := business.PrepareOrderLookup(&rawCode, &rawPhone)
	if errOut != nil {
		return errOut
	}
	dbErr := errResult("DB_ERROR", "Không thể tra cứu đơn hàng lúc này, anh/chị vui lòng thử lại sau ạ.")
	o, err := verifyOrderOwner(ctx, d.Pool, in.OrderCode, in.Phone)
	if err != nil {
		return dbErr
	}
	if o == nil {
		return verificationFailed()
	}
	items, _ := store.DecodeAny(o.Items).([]any)
	var skus []string
	for _, it := range items {
		if m, ok := it.(map[string]any); ok && store.Truthy(m["sku"]) {
			skus = append(skus, strings.ToUpper(business.PyStrip(business.PyStr(m["sku"]))))
		}
	}
	warranty := map[string]int64{}
	if len(skus) > 0 {
		rows, err := d.Pool.Query(ctx, "SELECT sku, warranty_months FROM products WHERE sku = ANY($1)", skus)
		if err != nil {
			return dbErr
		}
		for rows.Next() {
			var s string
			var m int64
			if err := rows.Scan(&s, &m); err != nil {
				rows.Close()
				return dbErr
			}
			warranty[s] = m
		}
		if rows.Err() != nil {
			rows.Close()
			return dbErr
		}
		rows.Close()
	}
	created := time.Now()
	if o.CreatedAt != nil {
		created = *o.CreatedAt
	}
	iw := []any{}
	for _, it := range items {
		m, _ := it.(map[string]any)
		if m == nil {
			continue
		}
		sku := business.PyStrip(business.PyStr(valueOr(m["sku"], "")))
		months, ok := warranty[strings.ToUpper(sku)]
		if !ok {
			if months, ok = warranty[sku]; !ok {
				months = 12
			}
		}
		qty := int64(1)
		if q, ok := business.PyInt(valueOr(m["qty"], int64(1))); ok {
			qty = q
		}
		entry := map[string]any{"sku": sku, "name": business.PyStr(valueOr(m["name"], "")), "qty": qty}
		for k, v := range business.WarrantyStatus(created, months, time.Now()) {
			entry[k] = v
		}
		iw = append(iw, entry)
	}
	createdISO := store.PyISO(created)
	orderPayload := map[string]any{"order_code": o.OrderCode, "order_status": o.OrderStatus, "payment_status": o.PaymentStatus,
		"payment_method": o.PaymentMethod, "installment_months": o.InstallmentMonths, "subtotal": o.Subtotal,
		"discount": o.Discount, "total": o.Total, "created_at": createdISO}
	return map[string]any{"ok": true, "verified": true, "order_code": o.OrderCode, "order": orderPayload,
		"items_warranty": iw, "message": fmt.Sprintf("Đã xác thực đơn %s (trạng thái: %s, thanh toán: %s).",
			o.OrderCode, o.OrderStatus, o.PaymentStatus)}
}

func valueOr(v, def any) any {
	if v == nil {
		return def
	}
	return v
}

func toolUpsertSupportTicket(ctx context.Context, d *Deps, args map[string]any, _ ToolConfig) map[string]any {
	summary, err := reqStr(args, "summary")
	if err != nil {
		return wrapArgErr(err)
	}
	priority := "normal"
	if p, err := optStr(args, "priority"); err != nil {
		return wrapArgErr(err)
	} else if _, has := args["priority"]; has {
		if p == nil {
			priority = ""
		} else {
			priority = *p
		}
	}
	var prioPtr *string
	if _, has := args["priority"]; !has || args["priority"] != nil {
		prioPtr = &priority
	}
	oc, err := optStr(args, "order_code")
	if err != nil {
		return wrapArgErr(err)
	}
	et, err := optStr(args, "existing_ticket_code")
	if err != nil {
		return wrapArgErr(err)
	}
	ph, err := optStr(args, "phone")
	if err != nil {
		return wrapArgErr(err)
	}
	in, errOut := business.PrepareTicketUpsert(summary, prioPtr, anyOf(oc), anyOf(et), anyOf(ph))
	if errOut != nil {
		return errOut
	}
	comment := map[string]any{"text": in.Summary, "created_at": business.PyISOTime(time.Now())}
	var t *store.Ticket
	var action string
	var early map[string]any
	err = pgx.BeginFunc(ctx, d.Pool, func(tx pgx.Tx) error {
		verified := ""
		if in.OrderCode != "" {
			o, err := verifyOrderOwner(ctx, tx, in.OrderCode, in.Phone)
			if err != nil {
				return err
			}
			if o == nil {
				early = verificationFailed()
				return nil
			}
			verified = in.OrderCode
		}
		if in.ExistingTicketCode != "" {
			var err error
			t, err = store.ScanTicket(tx.QueryRow(ctx, "SELECT "+store.TicketColumns+` FROM tickets WHERE code = $1
				AND kind = 'warranty' AND status IN ('open', 'in_progress') FOR UPDATE`, in.ExistingTicketCode))
			if err != nil {
				return err
			}
			if t == nil {
				early = errResult("TICKET_NOT_FOUND", fmt.Sprintf("Không tìm thấy phiếu bảo hành %s đang mở.", in.ExistingTicketCode))
				return nil
			}
			if t.OrderCode != nil {
				if *t.OrderCode != verified {
					o, err := verifyOrderOwner(ctx, tx, *t.OrderCode, in.Phone)
					if err != nil {
						return err
					}
					if o == nil {
						early = verificationFailed()
						return nil
					}
				}
			} else {
				owner := ""
				if s, ok := t.Payload["customer_phone"].(string); ok {
					owner = business.NormalizeVNPhone(s)
				}
				if owner == "" || owner != in.Phone {
					early = verificationFailed()
					return nil
				}
			}
		}
		if t == nil && in.OrderCode != "" {
			var err error
			t, err = store.ScanTicket(tx.QueryRow(ctx, "SELECT "+store.TicketColumns+` FROM tickets WHERE order_code = $1
				AND kind = 'warranty' AND status IN ('open', 'in_progress') ORDER BY id DESC LIMIT 1 FOR UPDATE`, in.OrderCode))
			if err != nil {
				return err
			}
		}
		if t != nil {
			t.Comments = append(t.Comments, comment)
			t.Priority = business.MergePriority(t.Priority, in.Priority)
			action = "updated"
			return store.SaveTicket(ctx, tx, t)
		}
		payload := map[string]any{}
		if in.Phone != "" {
			payload["customer_phone"] = in.Phone
		}
		var ocp *string
		if in.OrderCode != "" {
			c := in.OrderCode
			ocp = &c
		}
		t = &store.Ticket{Kind: "warranty", OrderCode: ocp, Status: "open", Priority: in.Priority, Summary: in.Summary,
			Payload: payload, Comments: []any{comment}}
		action = "created"
		return store.InsertTicket(ctx, tx, t, "BH")
	})
	if err != nil {
		return errResult("DB_ERROR", "Không thể ghi nhận phiếu bảo hành lúc này, anh/chị vui lòng thử lại sau ạ.")
	}
	if early != nil {
		return early
	}
	var ocOut any
	if t.OrderCode != nil {
		ocOut = *t.OrderCode
	}
	ticket := map[string]any{"id": t.ID, "code": t.Code, "kind": t.Kind, "order_code": ocOut, "status": t.Status,
		"priority": t.Priority, "summary": t.Summary, "comments": t.Comments, "comment_count": len(t.Comments)}
	msg := fmt.Sprintf("Đã tạo phiếu bảo hành %s.", t.Code)
	if action == "updated" {
		msg = fmt.Sprintf("Đã gộp thêm thông tin vào phiếu bảo hành %s đang mở.", t.Code)
	}
	return map[string]any{"ok": true, "action": action, "code": t.Code, "ticket": ticket, "message": msg}
}

func anyOf(p *string) any {
	if p == nil {
		return nil
	}
	return *p
}

// ---- request_owner_approval ----

func toolRequestOwnerApproval(ctx context.Context, d *Deps, args map[string]any, cfg ToolConfig) map[string]any {
	kind, err := reqStr(args, "kind")
	if err != nil {
		return wrapArgErr(err)
	}
	summary, err := reqStr(args, "summary")
	if err != nil {
		return wrapArgErr(err)
	}
	oc, err := optStr(args, "order_code")
	if err != nil {
		return wrapArgErr(err)
	}
	pct, err := optInt(args, "requested_discount_pct")
	if err != nil {
		return wrapArgErr(err)
	}
	phone, err := optStr(args, "phone")
	if err != nil {
		return wrapArgErr(err)
	}
	var pctAny any
	if pct != nil {
		pctAny = *pct
	}
	data, errOut := business.PrepareApprovalRequest(&kind, summary, anyOf(oc), pctAny)
	if errOut != nil {
		return errOut
	}
	draft := map[string]any{}
	sum := data.Summary
	sid := cfg.ChatSessionID
	if data.Kind == "b2b_discount" && data.OrderCode == "" && sid != "" {
		basket := business.DiscountItemsKey(cfg.DiscountDraftItems)
		if basket == nil {
			return errResult("QUOTE_REQUIRED", "Cần báo giá đủ SKU và số lượng trước khi xin duyệt chiết khấu.")
		}
		draft = map[string]any{"draft_session_id": sid, "draft_items": basket}
		keys := make([]string, 0, len(basket))
		for k := range basket {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		parts := make([]string, len(keys))
		for i, k := range keys {
			parts[i] = fmt.Sprintf("%s × %d", k, basket[k])
		}
		sum = fmt.Sprintf("Giỏ hàng xin duyệt: %s. %s", strings.Join(parts, ", "), sum)
	}
	comment := map[string]any{"text": sum, "created_at": business.PyISOTime(time.Now())}
	var t *store.Ticket
	var action string
	var early map[string]any
	err = pgx.BeginFunc(ctx, d.Pool, func(tx pgx.Tx) error {
		var candidates []any
		hasCandidates := false
		if data.OrderCode != "" {
			o, err := store.GetOrderByCode(ctx, tx, data.OrderCode)
			if err != nil {
				return err
			}
			if o == nil {
				early = errResult("ORDER_NOT_FOUND", fmt.Sprintf("Không tìm thấy đơn hàng %s trong hệ thống. Anh/chị kiểm tra lại mã đơn giúp em ạ.", data.OrderCode))
				return nil
			}
			denied, err := authorizeOrderAccess(ctx, tx, o, data.OrderCode, phone, cfg)
			if err != nil {
				return err
			}
			if denied != nil {
				early = denied
				return nil
			}
			if data.Kind == "b2b_discount" && (o.PaymentStatus != "pending" || o.OrderStatus == "refund_approved" || o.OrderStatus == "cancelled") {
				early = errResult("ORDER_NOT_DISCOUNTABLE", fmt.Sprintf("Đơn %s đã thanh toán hoặc đã đóng nên không xin "+
					"thêm chiết khấu được. Với giỏ hàng mới, hãy gọi calculate_quote "+
					"cho đúng SKU và số lượng rồi gửi lại yêu cầu không kèm order_code.", data.OrderCode))
				return nil
			}
			if data.Kind == "receipt_review" {
				if candidates, err = payments.ListUnmatchedTransferCandidates(ctx, tx, o.Total, 5); err != nil {
					return err
				}
				hasCandidates = true
			}
			kindFilter := "payload->>'approval_kind' = $2"
			qargs := []any{data.OrderCode, data.Kind}
			if data.Kind == "b2b_discount" {
				kindFilter = "(payload->>'approval_kind' = $2 OR payload->>'approval_kind' IS NULL)"
			}
			open, err := store.CollectTickets(tx.Query(ctx, "SELECT "+store.TicketColumns+` FROM tickets WHERE kind = 'approval'
				AND status IN ('pending','open') AND order_code = $1 AND `+kindFilter+` ORDER BY id DESC FOR UPDATE`, qargs...))
			if err != nil {
				return err
			}
			for _, x := range open {
				if v, _ := x.Payload["chat_session_id"].(string); v == sid && (sid != "" || x.Payload["chat_session_id"] == nil) {
					t = x
					break
				}
			}
		} else if data.Kind == "b2b_discount" && sid != "" && draft["draft_items"] != nil {
			open, err := store.CollectTickets(tx.Query(ctx, "SELECT "+store.TicketColumns+` FROM tickets WHERE kind = 'approval'
				AND status IN ('pending','open') AND order_code IS NULL AND payload->>'approval_kind' = 'b2b_discount'
				AND payload->>'draft_session_id' = $1 ORDER BY id DESC FOR UPDATE`, sid))
			if err != nil {
				return err
			}
			target, _ := json.Marshal(draft["draft_items"])
			for _, x := range open {
				got, _ := json.Marshal(normalizeBasket(x.Payload["draft_items"]))
				if x.OrderCode == nil && x.Payload["draft_session_id"] == sid && string(got) == string(target) {
					t = x
					break
				}
			}
		}
		if t != nil {
			t.Comments = append(t.Comments, comment)
			t.Summary = sum
			t.Payload["approval_kind"] = data.Kind
			if data.RequestedDiscountPct != nil {
				t.Payload["requested_discount_pct"] = *data.RequestedDiscountPct
			}
			if hasCandidates {
				t.Payload["candidate_transfers"] = nonNilList(candidates)
			}
			action = "updated"
			return store.SaveTicket(ctx, tx, t)
		}
		payload := map[string]any{"approval_kind": data.Kind, "requested_discount_pct": nil}
		if data.RequestedDiscountPct != nil {
			payload["requested_discount_pct"] = *data.RequestedDiscountPct
		}
		for k, v := range draft {
			payload[k] = v
		}
		if sid != "" {
			payload["chat_session_id"] = sid
		}
		if hasCandidates {
			payload["candidate_transfers"] = nonNilList(candidates)
		}
		var ocp *string
		if data.OrderCode != "" {
			c := data.OrderCode
			ocp = &c
		}
		t = &store.Ticket{Kind: "approval", OrderCode: ocp, Status: "pending", Priority: data.Priority, Summary: sum,
			Payload: payload, Comments: []any{comment}}
		action = "created"
		return store.InsertTicket(ctx, tx, t, "AP")
	})
	if err != nil {
		return errResult("DB_ERROR", "Không thể gửi yêu cầu duyệt lúc này, anh/chị vui lòng thử lại sau ạ.")
	}
	if early != nil {
		return early
	}
	var ocOut any
	if t.OrderCode != nil {
		ocOut = *t.OrderCode
	}
	approval := map[string]any{"id": t.ID, "code": t.Code, "approval_kind": valueOr(t.Payload["approval_kind"], data.Kind),
		"order_code": ocOut, "status": t.Status, "priority": t.Priority, "summary": t.Summary,
		"requested_discount_pct": t.Payload["requested_discount_pct"], "comments": t.Comments}
	msg := fmt.Sprintf("Đã tạo yêu cầu %s chuyển chủ shop xem xét và phản hồi sớm.", t.Code)
	if action == "updated" {
		msg = fmt.Sprintf("Đã cập nhật thêm thông tin vào yêu cầu duyệt %s.", t.Code)
	}
	return map[string]any{"ok": true, "action": action, "code": t.Code, "approval": approval, "message": msg}
}

func nonNilList(l []any) []any {
	if l == nil {
		return []any{}
	}
	return l
}

// normalizeBasket đưa draft_items lưu trong DB (json.Number) về map[string]int64 để so sánh.
func normalizeBasket(v any) map[string]int64 {
	m, ok := v.(map[string]any)
	if !ok {
		return nil
	}
	out := map[string]int64{}
	for k, x := range m {
		n, _ := store.JSONInt(x)
		out[k] = n
	}
	return out
}
