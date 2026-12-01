package business

import (
	"encoding/json"
	"fmt"
	"math"
	"regexp"
	"strconv"
	"strings"
	"time"
)

const ExchangeWindowDays = 7

var (
	orderCodeRE    = regexp.MustCompile(`^DH-\d{4,}$`)
	ticketCodeRE   = regexp.MustCompile(`^BH-\d{4,}$`)
	approvalCodeRE = regexp.MustCompile(`^AP-\d{4,}$`)
	priorityRank   = map[string]int{"low": 0, "normal": 1, "high": 2, "urgent": 3}
	priorityAlias  = map[string]string{
		"low": "low", "thấp": "low", "thap": "low", "normal": "normal", "bình thường": "normal",
		"binh thuong": "normal", "medium": "normal", "high": "high", "cao": "high", "urgent": "urgent",
		"khẩn cấp": "urgent", "khan cap": "urgent", "khẩn": "urgent", "khan": "urgent",
	}
)

// PyStr mô phỏng str(x) của Python cho giá trị JSON.
func PyStr(v any) string {
	switch x := v.(type) {
	case nil:
		return "None"
	case string:
		return x
	case bool:
		if x {
			return "True"
		}
		return "False"
	case json.Number:
		return x.String()
	case float64:
		if x == math.Trunc(x) && math.Abs(x) < 1e16 {
			return strconv.FormatFloat(x, 'f', 1, 64)
		}
		return strconv.FormatFloat(x, 'g', -1, 64)
	case int:
		return strconv.Itoa(x)
	case int64:
		return strconv.FormatInt(x, 10)
	}
	b, _ := json.Marshal(v)
	return string(b)
}

// cleanAny port _clean_opt_str của aftersale_core: str(x).strip(), bỏ null/none/n/a.
func cleanAny(raw any) string {
	if raw == nil {
		return ""
	}
	cleaned := PyStrip(PyStr(raw))
	if cleaned == "" || nullStrings[strings.ToLower(cleaned)] {
		return ""
	}
	return cleaned
}

// CleanAny xuất cleanAny.
func CleanAny(raw any) string { return cleanAny(raw) }

func normalizeCode(raw string, re *regexp.Regexp) string {
	cleaned := strings.ToUpper(PyStrip(raw))
	if cleaned == "" || !re.MatchString(cleaned) {
		return ""
	}
	return cleaned
}

// NormalizeOrderCode chuẩn hóa DH-xxxx; "" nếu sai.
func NormalizeOrderCode(raw string) string { return normalizeCode(raw, orderCodeRE) }

// NormalizeTicketCode chuẩn hóa BH-xxxx; "" nếu sai.
func NormalizeTicketCode(raw string) string { return normalizeCode(raw, ticketCodeRE) }

// NormalizeApprovalCode chuẩn hóa AP-xxxx; "" nếu sai.
func NormalizeApprovalCode(raw string) string { return normalizeCode(raw, approvalCodeRE) }

// FormatCode trả "<prefix>-%04d".
func FormatCode(prefix string, id int64) string { return fmt.Sprintf("%s-%04d", prefix, id) }

// NormalizePriority trả low|normal|high|urgent; ok=false nếu giá trị lạ.
func NormalizePriority(raw *string) (string, bool) {
	if raw == nil || PyStrip(*raw) == "" {
		return "normal", true
	}
	key := strings.Join(PyFields(strings.ToLower(PyStrip(*raw))), " ")
	v, ok := priorityAlias[key]
	return v, ok
}

// MergePriority giữ mức ưu tiên cao hơn.
func MergePriority(current, incoming string) string {
	if _, ok := priorityRank[current]; !ok {
		current = "normal"
	}
	if _, ok := priorityRank[incoming]; !ok {
		incoming = "normal"
	}
	if priorityRank[incoming] > priorityRank[current] {
		return incoming
	}
	return current
}

// AddMonths cộng tháng, kẹp ngày cuối tháng.
func AddMonths(t time.Time, months int64) time.Time {
	if months < 0 {
		months = 0
	}
	idx := int64(t.Month()) - 1 + months
	year := int64(t.Year()) + idx/12
	month := time.Month(idx%12 + 1)
	last := time.Date(int(year), month+1, 0, 0, 0, 0, 0, time.UTC).Day()
	day := t.Day()
	if day > last {
		day = last
	}
	return time.Date(int(year), month, day, t.Hour(), t.Minute(), t.Second(), t.Nanosecond(), t.Location())
}

// WarrantyStatus port compute_warranty_status.
func WarrantyStatus(purchased time.Time, warrantyMonths int64, now time.Time) map[string]any {
	purchased = purchased.UTC()
	now = now.UTC()
	if warrantyMonths < 0 {
		warrantyMonths = 0
	}
	expires := AddMonths(purchased, warrantyMonths)
	remaining := expires.Sub(now).Seconds()
	inWarranty := remaining > 0
	var days int64
	if inWarranty {
		days = int64(math.Ceil(remaining / 86400))
	}
	exchange := !purchased.After(now) && now.Sub(purchased) <= ExchangeWindowDays*24*time.Hour
	return map[string]any{
		"warranty_months":         warrantyMonths,
		"warranty_expires_at":     PyISOTime(expires),
		"in_warranty":             inWarranty,
		"warranty_remaining_days": days,
		"exchange_1to1_eligible":  exchange,
	}
}

// PyISOTime là datetime.isoformat() cho thời điểm UTC.
func PyISOTime(t time.Time) string {
	u := t.UTC()
	s := u.Format("2006-01-02T15:04:05")
	if us := u.Nanosecond() / 1000; us != 0 {
		s += fmt.Sprintf(".%06d", us)
	}
	return s + "+00:00"
}

// OrderLookup là input đã chuẩn hóa của verify_and_lookup_order.
type OrderLookup struct{ OrderCode, Phone string }

// PrepareOrderLookup port prepare_order_lookup.
func PrepareOrderLookup(orderCode, phone *string) (*OrderLookup, map[string]any) {
	code := NormalizeOrderCode(derefS(orderCode))
	if code == "" {
		return nil, ToolError("INVALID_ORDER_CODE", "Anh/chị vui lòng cung cấp đúng mã đơn hàng dạng DH-xxxx ạ.")
	}
	if phone == nil || PyStrip(*phone) == "" {
		return nil, ToolError("MISSING_PHONE", "Để bảo mật thông tin đơn hàng, anh/chị cho em xin SĐT đặt hàng nhé.")
	}
	p := NormalizeVNPhone(*phone)
	if p == "" {
		return nil, ToolError("INVALID_PHONE", "Số điện thoại chưa đúng định dạng 10 số Việt Nam (vd 0901234567).")
	}
	return &OrderLookup{OrderCode: code, Phone: p}, nil
}

func derefS(p *string) string {
	if p == nil {
		return ""
	}
	return *p
}

// TicketUpsert là input đã chuẩn hóa của upsert_support_ticket.
type TicketUpsert struct {
	Summary, Priority, OrderCode, ExistingTicketCode, Phone string
}

// PrepareTicketUpsert port prepare_ticket_upsert.
func PrepareTicketUpsert(summary any, priority *string, orderCode, existingTicket, phone any) (*TicketUpsert, map[string]any) {
	sum := cleanAny(summary)
	if sum == "" {
		return nil, ToolError("MISSING_SUMMARY", "Anh/chị mô tả ngắn gọn tình trạng lỗi để em ghi nhận vào phiếu nhé.")
	}
	prio, ok := NormalizePriority(priority)
	if !ok {
		return nil, ToolError("INVALID_PRIORITY", "Mức ưu tiên chỉ hỗ trợ: low, normal, high hoặc urgent.")
	}
	in := &TicketUpsert{Summary: sum, Priority: prio}
	if c := cleanAny(orderCode); c != "" {
		if in.OrderCode = NormalizeOrderCode(c); in.OrderCode == "" {
			return nil, ToolError("INVALID_ORDER_CODE", "Mã đơn hàng chưa đúng định dạng DH-xxxx.")
		}
	}
	if c := cleanAny(existingTicket); c != "" {
		if in.ExistingTicketCode = NormalizeTicketCode(c); in.ExistingTicketCode == "" {
			return nil, ToolError("INVALID_TICKET_CODE", "Mã phiếu bảo hành chưa đúng định dạng BH-xxxx.")
		}
	}
	cp := cleanAny(phone)
	invalidPhone := ToolError("INVALID_PHONE", "Số điện thoại chưa đúng định dạng 10 số Việt Nam (vd 0901234567).")
	if in.OrderCode != "" || in.ExistingTicketCode != "" {
		if cp == "" {
			return nil, ToolError("MISSING_PHONE", "Để bảo mật phiếu bảo hành và đơn hàng, anh/chị cho em xin SĐT đặt hàng nhé.")
		}
		if in.Phone = NormalizeVNPhone(cp); in.Phone == "" {
			return nil, invalidPhone
		}
	} else if cp != "" {
		if in.Phone = NormalizeVNPhone(cp); in.Phone == "" {
			return nil, invalidPhone
		}
	}
	return in, nil
}

// ---- approval_core thuần ----

const (
	MinB2BApprovalDiscountPct = 11
	MaxB2BApprovalDiscountPct = 50
)

// AwaitingApprovalStatuses là trạng thái phiếu đang chờ chủ shop.
var AwaitingApprovalStatuses = map[string]bool{"pending": true, "open": true}

var orderRequiredApprovalKinds = map[string]bool{"receipt_review": true, "refund_exception": true}

var approvalKindAliases = map[string]string{
	"b2b_discount": "b2b_discount", "bulk_discount": "b2b_discount", "wholesale_discount": "b2b_discount",
	"wholesale": "b2b_discount", "discount": "b2b_discount", "giam gia si": "b2b_discount",
	"giảm giá sỉ": "b2b_discount", "giam si": "b2b_discount", "giảm sỉ": "b2b_discount",
	"chiet khau": "b2b_discount", "chiết khấu": "b2b_discount", "receipt_review": "receipt_review",
	"receipt": "receipt_review", "bill": "receipt_review", "bill nghi van": "receipt_review",
	"bill nghi vấn": "receipt_review", "nghi van": "receipt_review", "nghi vấn": "receipt_review",
	"refund_exception": "refund_exception", "refund": "refund_exception", "exchange": "refund_exception",
	"doi tra": "refund_exception", "đổi trả": "refund_exception", "hoan tien": "refund_exception",
	"hoàn tiền": "refund_exception",
}

// DiscountItemsKey port discount_items_key: {SKU: tổng qty}; nil nếu giỏ không hợp lệ.
func DiscountItemsKey(items []map[string]any) map[string]int64 {
	if len(items) == 0 {
		return nil
	}
	out := map[string]int64{}
	for _, it := range items {
		sku, ok := it["sku"].(string)
		qty, okQty := strictInt(it["qty"])
		if !ok || PyStrip(sku) == "" || !okQty || qty < 1 {
			return nil
		}
		out[strings.ToUpper(PyStrip(sku))] += qty
	}
	return out
}

// OrderUpdatesForDecision port compute_order_updates_for_decision.
func OrderUpdatesForDecision(kind, decision string) map[string]string {
	if kind == "receipt_review" {
		if decision == "approved" {
			return map[string]string{"payment_status": "paid", "order_status": "confirmed"}
		}
		return map[string]string{"payment_status": "pending"}
	}
	if kind == "refund_exception" && decision == "approved" {
		return map[string]string{"order_status": "refund_approved"}
	}
	return map[string]string{}
}

// ApprovalRequest là input đã chuẩn hóa của request_owner_approval.
type ApprovalRequest struct {
	Kind, Summary, OrderCode, Priority string
	RequestedDiscountPct               *int64
}

// PrepareApprovalRequest port prepare_approval_request.
func PrepareApprovalRequest(kind *string, summary any, orderCode any, requestedPct any) (*ApprovalRequest, map[string]any) {
	var norm string
	if kind != nil && PyStrip(*kind) != "" {
		norm = approvalKindAliases[strings.Join(PyFields(strings.ToLower(PyStrip(*kind))), " ")]
	}
	if norm == "" {
		return nil, ToolError("INVALID_APPROVAL_KIND", "Loại yêu cầu duyệt chỉ hỗ trợ: b2b_discount, receipt_review hoặc refund_exception.")
	}
	if summary == nil || PyStrip(PyStr(summary)) == "" {
		return nil, ToolError("MISSING_SUMMARY", "Vui lòng mô tả rõ lý do cần chủ shop phê duyệt ạ.")
	}
	req := &ApprovalRequest{Kind: norm, Summary: PyStrip(PyStr(summary)), Priority: "normal"}
	if orderCode != nil && PyStrip(PyStr(orderCode)) != "" {
		cleaned := PyStrip(PyStr(orderCode))
		if !nullStrings[strings.ToLower(cleaned)] {
			if req.OrderCode = NormalizeOrderCode(cleaned); req.OrderCode == "" {
				return nil, ToolError("INVALID_ORDER_CODE", "Mã đơn hàng chưa đúng định dạng DH-xxxx.")
			}
		}
	}
	if orderRequiredApprovalKinds[norm] && req.OrderCode == "" {
		return nil, ToolError("MISSING_ORDER_CODE", "Yêu cầu duyệt biên lai hoặc đổi trả/hoàn tiền bắt buộc phải có mã đơn hàng hợp lệ (DH-xxxx).")
	}
	invalidPct := ToolError("INVALID_DISCOUNT_PCT", "Mức chiết khấu đề xuất phải là số nguyên phần trăm hợp lệ.")
	if requestedPct != nil {
		n, ok := pyInt(requestedPct)
		if !ok {
			return nil, invalidPct
		}
		req.RequestedDiscountPct = &n
	}
	if norm == "b2b_discount" {
		if req.RequestedDiscountPct == nil {
			return nil, ToolError("MISSING_DISCOUNT_PCT", fmt.Sprintf(
				"Vui lòng nêu rõ mức chiết khấu sỉ (%%) cần chủ shop phê duyệt (từ %d%% đến %d%%).",
				MinB2BApprovalDiscountPct, MaxB2BApprovalDiscountPct))
		}
		if p := *req.RequestedDiscountPct; p < MinB2BApprovalDiscountPct || p > MaxB2BApprovalDiscountPct {
			return nil, ToolError("INVALID_DISCOUNT_PCT", fmt.Sprintf(
				"Chiết khấu sỉ cần chủ shop duyệt phải nằm trong khoảng %d%% đến %d%% (mức từ 10%% trở xuống không cần tạo phiếu duyệt).",
				MinB2BApprovalDiscountPct, MaxB2BApprovalDiscountPct))
		}
	} else if p := req.RequestedDiscountPct; p != nil && (*p < 1 || *p > MaxB2BApprovalDiscountPct) {
		return nil, ToolError("INVALID_DISCOUNT_PCT", fmt.Sprintf(
			"Mức chiết khấu đề xuất phải nằm trong khoảng 1%% đến %d%%.", MaxB2BApprovalDiscountPct))
	}
	if norm == "receipt_review" {
		req.Priority = "high"
	}
	return req, nil
}

// NormalizePaymentMethod port normalize_payment_method.
func NormalizePaymentMethod(raw string) string {
	key := strings.ReplaceAll(strings.ToLower(PyStrip(raw)), " ", "_")
	switch key {
	case "vietqr", "qr", "bank_transfer", "chuyen_khoan":
		return "vietqr"
	case "installment", "tra_gop":
		return "installment"
	case "cod":
		return "cod"
	}
	return ""
}

// NormalizeApprovalKind trả b2b_discount|receipt_review|refund_exception; "" nếu không hỗ trợ.
func NormalizeApprovalKind(raw string) string {
	if PyStrip(raw) == "" {
		return ""
	}
	return approvalKindAliases[strings.Join(PyFields(strings.ToLower(PyStrip(raw))), " ")]
}
