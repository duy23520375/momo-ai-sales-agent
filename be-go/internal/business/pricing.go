package business

import (
	"fmt"
	"net/url"
	"regexp"
	"strings"
)

const InstallmentMinTotal int64 = 1_500_000

// ValidInstallmentMonths là kỳ hạn trả góp 0% hợp lệ.
var ValidInstallmentMonths = map[int64]bool{3: true, 6: true}

// ProductLike là phần sản phẩm cần cho báo giá.
type ProductLike struct {
	SKU                  string
	Name                 string
	Price                int64
	Stock                int64
	WholesaleMinQty      int64
	WholesaleDiscountPct int64
}

// QuoteItem là một dòng yêu cầu (qty là giá trị JSON thô để kiểm kiểu như Python).
type QuoteItem struct {
	SKU string
	Qty any
}

// QuoteLine là một dòng báo giá.
type QuoteLine struct {
	SKU       string `json:"sku"`
	Name      string `json:"name"`
	Qty       int64  `json:"qty"`
	UnitPrice int64  `json:"unit_price"`
	LineTotal int64  `json:"line_total"`
}

// Installment là lịch trả góp.
type Installment struct {
	Months       int64 `json:"months"`
	Monthly      int64 `json:"monthly"`
	FinalMonthly int64 `json:"final_monthly"`
}

// Quote là kết quả compute_quote.
type Quote struct {
	Type        string       `json:"type"`
	Lines       []QuoteLine  `json:"lines"`
	Subtotal    int64        `json:"subtotal"`
	Discount    int64        `json:"discount"`
	Total       int64        `json:"total"`
	Installment *Installment `json:"installment"`
	Warnings    []string     `json:"warnings"`
}

// AsMap đổi Quote sang map để ghép vào kết quả tool.
func (q Quote) AsMap() map[string]any {
	return map[string]any{
		"type": q.Type, "lines": q.Lines, "subtotal": q.Subtotal, "discount": q.Discount,
		"total": q.Total, "installment": q.Installment, "warnings": q.Warnings,
	}
}

// strictInt mô phỏng isinstance(x, int) and not bool cho giá trị JSON đã giải mã.
func strictInt(v any) (int64, bool) {
	switch x := v.(type) {
	case int:
		return int64(x), true
	case int64:
		return x, true
	}
	if n, ok := v.(interface{ Int64() (int64, error) }); ok {
		if s, ok := v.(fmt.Stringer); ok && !strings.ContainsAny(s.String(), ".eE") {
			if i, err := n.Int64(); err == nil {
				return i, true
			}
		}
	}
	return 0, false
}

// StrictInt xuất strictInt.
func StrictInt(v any) (int64, bool) { return strictInt(v) }

// RoundHalfUpPct = round_half_up(amount * pct / 100) với amount, pct ≥ 0.
func RoundHalfUpPct(amount, pct int64) int64 {
	return (amount*pct*2 + 100) / 200
}

// MaxLineQty giới hạn số lượng mỗi dòng để tránh tràn int64 khi cộng dồn nhiều dòng trùng SKU.
const MaxLineQty int64 = 1_000_000

// ComputeQuote port pricing_core.compute_quote (số nguyên VND, ROUND_HALF_UP, trả góp ROUND_UP).
func ComputeQuote(products map[string]ProductLike, items []QuoteItem, installmentMonths *int64, approvedPct *int64) Quote {
	lookup := map[string]ProductLike{}
	for k, v := range products {
		lookup[strings.ToUpper(PyStrip(k))] = v
	}
	q := Quote{Type: "quote", Lines: []QuoteLine{}, Warnings: []string{}}
	totals := map[string]int64{}
	var ordered []string
	for _, it := range items {
		sku := strings.ToUpper(PyStrip(it.SKU))
		qty, ok := strictInt(it.Qty)
		if !ok || sku == "" || qty <= 0 || qty > MaxLineQty || totals[sku] > MaxLineQty-qty {
			q.Warnings = append(q.Warnings, "INVALID_ITEM:"+sku)
			continue
		}
		if _, seen := totals[sku]; !seen {
			ordered = append(ordered, sku)
		}
		totals[sku] += qty
	}
	var subtotal, totalQty int64
	var matched []ProductLike
	for _, sku := range ordered {
		qty := totals[sku]
		p, ok := lookup[sku]
		switch {
		case !ok:
			q.Warnings = append(q.Warnings, "UNKNOWN_SKU:"+sku)
			continue
		case p.Stock <= 0:
			q.Warnings = append(q.Warnings, "OUT_OF_STOCK:"+p.SKU)
			continue
		case qty > p.Stock:
			q.Warnings = append(q.Warnings, fmt.Sprintf("INSUFFICIENT_STOCK:%s:available=%d", p.SKU, p.Stock))
			continue
		}
		line := p.Price * qty
		subtotal += line
		totalQty += qty
		matched = append(matched, p)
		q.Lines = append(q.Lines, QuoteLine{SKU: p.SKU, Name: p.Name, Qty: qty, UnitPrice: p.Price, LineTotal: line})
	}
	var pct *int64
	if approvedPct != nil {
		v := *approvedPct
		pct = &v
	} else if len(matched) > 0 && totalQty > 0 {
		minQty, minPct := matched[0].WholesaleMinQty, matched[0].WholesaleDiscountPct
		for _, p := range matched[1:] {
			if p.WholesaleMinQty < minQty {
				minQty = p.WholesaleMinQty
			}
			if p.WholesaleDiscountPct < minPct {
				minPct = p.WholesaleDiscountPct
			}
		}
		if totalQty >= minQty {
			pct = &minPct
		}
	}
	var discount int64
	if pct != nil && *pct > 0 {
		discount = RoundHalfUpPct(subtotal, *pct)
	}
	total := subtotal - discount
	if total < 0 {
		total = 0
	}
	q.Subtotal, q.Discount, q.Total = subtotal, discount, total
	if installmentMonths != nil {
		m := *installmentMonths
		switch {
		case !ValidInstallmentMonths[m]:
			q.Warnings = append(q.Warnings, fmt.Sprintf("INSTALLMENT_NOT_ELIGIBLE:months=%d", m))
		case total < InstallmentMinTotal:
			q.Warnings = append(q.Warnings, "INSTALLMENT_NOT_ELIGIBLE:min_total=1500000")
		default:
			monthly := (total + m - 1) / m
			q.Installment = &Installment{Months: m, Monthly: monthly, FinalMonthly: total - monthly*(m-1)}
		}
	}
	return q
}

// DiscountedTotals port compute_discounted_order_totals.
func DiscountedTotals(subtotal, pct int64) (int64, int64) {
	discount := RoundHalfUpPct(subtotal, pct)
	total := subtotal - discount
	if total < 0 {
		total = 0
	}
	return discount, total
}

// FormatVND in số kiểu "1.590.000".
func FormatVND(n int64) string {
	neg := n < 0
	if neg {
		n = -n
	}
	s := fmt.Sprintf("%d", n)
	var b strings.Builder
	for i, c := range s {
		if i > 0 && (len(s)-i)%3 == 0 {
			b.WriteByte('.')
		}
		b.WriteRune(c)
	}
	if neg {
		return "-" + b.String()
	}
	return b.String()
}

// ---- VietQR (be/app/services/vietqr.py) ----

const (
	TransferUnavailable = "Thông tin chuyển khoản đang được cập nhật. Vui lòng chờ shop thông báo trước khi thanh toán."
	DemoTransferNotice  = "Thông tin thanh toán. Vui lòng chuyển tiền."
)

// ShopBank là cấu hình tài khoản nhận tiền.
type ShopBank struct {
	BankID, AccountNo, AccountName string
	AllowDemo                      bool
}

var (
	alnumRE  = regexp.MustCompile(`^[A-Za-z0-9]+$`)
	digitsRE = regexp.MustCompile(`^[0-9]+$`)
	zerosRE  = regexp.MustCompile(`-0+-`)
	allZero  = regexp.MustCompile(`^0+$`)
)

// SetupAvailable port payment_setup_available.
func (b ShopBank) SetupAvailable() bool {
	bank, acc, name := PyStrip(b.BankID), PyStrip(b.AccountNo), PyStrip(b.AccountName)
	return alnumRE.MatchString(bank) && digitsRE.MatchString(acc) && name != "" &&
		(b.AllowDemo || (strings.Trim(acc, "0") != "" && strings.ToLower(name) != "techdesk demo"))
}

// HasTransferDetails port has_transfer_details.
func HasTransferDetails(artifact map[string]any) bool {
	raw, _ := artifact["url"].(string)
	if raw == "" {
		return false
	}
	u, err := url.Parse(raw)
	if err != nil || u.Scheme != "https" || u.Hostname() != "img.vietqr.io" {
		return false
	}
	if demo, ok := artifact["is_demo"].(bool); ok && demo {
		return false
	}
	acc := PyStrip(fmt.Sprint(valueOr(artifact["account_no"], "")))
	name := strings.ToLower(PyStrip(fmt.Sprint(valueOr(artifact["account_name"], ""))))
	return !(zerosRE.MatchString(u.Path) || allZero.MatchString(acc) || name == "techdesk demo")
}

func valueOr(v any, def any) any {
	if v == nil {
		return def
	}
	return v
}

// pyQuote mô phỏng urllib.parse.quote(s, safe="").
func pyQuote(s string) string {
	var b strings.Builder
	for _, c := range []byte(s) {
		if (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || strings.IndexByte("_.-~", c) >= 0 {
			b.WriteByte(c)
		} else {
			fmt.Fprintf(&b, "%%%02X", c)
		}
	}
	return b.String()
}

// BuildVietQRURL port build_vietqr_url.
func BuildVietQRURL(amount int64, addInfo, bankID, accountNo, accountName string) string {
	return fmt.Sprintf("https://img.vietqr.io/image/%s-%s-compact2.png?amount=%d&addInfo=%s&accountName=%s",
		bankID, accountNo, amount, pyQuote(PyStrip(addInfo)), pyQuote(PyStrip(accountName)))
}

// PaymentQRArtifact port payment_qr_artifact.
func (b ShopBank) PaymentQRArtifact(total int64, orderCode string) map[string]any {
	art := map[string]any{"type": "qr", "order_code": orderCode, "amount": total, "url": ""}
	if b.SetupAvailable() {
		bank, acc, name := PyStrip(b.BankID), PyStrip(b.AccountNo), PyStrip(b.AccountName)
		art["url"] = BuildVietQRURL(total, orderCode, bank, acc, name)
		art["bank_id"], art["account_no"], art["account_name"], art["add_info"] = bank, acc, name, orderCode
		if !HasTransferDetails(art) {
			art["is_demo"] = true
		}
	}
	return art
}

// CheckoutPaymentMessage port checkout_payment_message.
func CheckoutPaymentMessage(orderCode string, total int64, available, isDemo bool) string {
	instruction := TransferUnavailable
	if available {
		instruction = "Anh/chị vui lòng quét mã VietQR trong cuộc trò chuyện và giữ nguyên nội dung chuyển khoản " +
			orderCode + ". Shop sẽ đối chiếu giao dịch trước khi xử lý đơn."
	}
	if isDemo {
		instruction = DemoTransferNotice
	}
	return fmt.Sprintf("Dạ đơn **%s** đã được tạo. Tổng thanh toán **%s₫**. %s", orderCode, FormatVND(total), instruction)
}
