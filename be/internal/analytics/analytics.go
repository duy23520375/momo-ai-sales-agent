// Package analytics port be/app/services/admin_analytics.py: trợ lý số liệu cho Chủ shop (hiểu câu
// hỏi tiếng Việt, tính doanh thu/top bán chạy/tồn kho bằng số nguyên VND, giờ Việt Nam).
package analytics

import (
	"fmt"
	"math"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"techdesk.local/be/internal/business"
	"techdesk.local/be/internal/catalog"
	"techdesk.local/be/internal/store"
)

// VNTZ là múi giờ nghiệp vụ UTC+7.
var VNTZ = time.FixedZone("UTC+07:00", 7*3600)

const (
	LowStockThreshold     = 5
	overstockLookbackDays = 30
	defaultLimit          = 5
	maxLimit              = 20
)

// ExcludedOrderStatuses không tính doanh thu.
var ExcludedOrderStatuses = []string{"cancelled", "refund_approved"}

// Suggestions là gợi ý câu hỏi.
var Suggestions = []string{"Doanh thu tuần này", "Doanh thu tháng này so với tháng trước", "Doanh thu quý này",
	"Doanh thu năm nay", "Top 5 sản phẩm bán chạy tháng này", "Sản phẩm nào tồn kho nhiều?",
	"Sản phẩm nào sắp hết hàng?", "Tổng quan tuần này"}

// Query là ý định + kỳ thống kê.
type Query struct {
	Intent           string
	Period           string
	Offset           int
	Limit            int
	ComparisonOffset *int
	SKU              string
	Sales            *Query
	// ByPaymentStatus: câu hỏi muốn tách doanh thu theo trạng thái thanh toán (đã/chờ thanh toán/chờ rà soát).
	ByPaymentStatus bool
}

func help() Query { return Query{Intent: "help", Period: "month", Limit: defaultLimit} }

var wordPatternCache sync.Map

func has(q string, patterns ...string) bool {
	for _, p := range patterns {
		v, ok := wordPatternCache.Load(p)
		if !ok {
			v, _ = wordPatternCache.LoadOrStore(p, regexp.MustCompile(`\b`+p+`\b`))
		}
		if v.(*regexp.Regexp).MatchString(q) {
			return true
		}
	}
	return false
}

var (
	explicitRE = regexp.MustCompile(`\b(thang|quy)\s+(\d+)(?:\s*(?:/|nam\s+)\s*(\d+))?\b`)
	yearRE     = regexp.MustCompile(`\bnam\s+(\d+)\b`)
	relativeRE = regexp.MustCompile(`\b(hom|tuan|thang|quy|nam)\s+(nay|qua|truoc|vua roi|ngoai)\b`)
	combineRE  = regexp.MustCompile(`\b(?:va|kem)\s+(top|san pham|mat hang|doanh thu)\b`)
	limitRE    = regexp.MustCompile(`\btop\s*(\d{1,2})\b|\b(\d{1,2})\s*(?:san pham|mon|sp|ma)\b`)
	skuRE      = regexp.MustCompile(`\b[a-z]{2,8}-\d{3,}\b`)
)

type errPeriod struct{}

func (errPeriod) Error() string { return "invalid period" }

func atoi(s string) int { n, _ := strconv.Atoi(s); return n }

func periodRequest(q string, now time.Time) (string, int, error) {
	local := now.In(VNTZ)
	if m := explicitRE.FindStringSubmatch(q); m != nil {
		number := atoi(m[2])
		year := local.Year()
		if m[3] != "" {
			year = atoi(m[3])
		}
		if !(2 <= year && year < 9999) {
			return "", 0, errPeriod{}
		}
		if m[1] == "thang" && number >= 1 && number <= 12 {
			return "month", (year-local.Year())*12 + number - int(local.Month()), nil
		}
		if m[1] == "quy" && number >= 1 && number <= 4 {
			return "quarter", (year-local.Year())*4 + number - 1 - (int(local.Month())-1)/3, nil
		}
		return "", 0, errPeriod{}
	}
	if m := yearRE.FindStringSubmatch(q); m != nil {
		year := atoi(m[1])
		if !(2 <= year && year < 9999) {
			return "", 0, errPeriod{}
		}
		return "year", year - local.Year(), nil
	}
	if has(q, `tuan\s+\d+`, `ngay\s+\d+`, `\d{1,2}/\d{1,2}`) || has(q, `tu ngay`) {
		return "", 0, errPeriod{}
	}
	if m := relativeRE.FindStringSubmatch(q); m != nil {
		p := map[string]string{"hom": "day", "tuan": "week", "thang": "month", "quy": "quarter", "nam": "year"}[m[1]]
		if m[2] == "nay" {
			return p, 0, nil
		}
		return p, -1, nil
	}
	switch {
	case has(q, `trong ngay`):
		return "day", 0, nil
	case has(q, `tuan`):
		return "week", 0, nil
	case has(q, `quy`):
		return "quarter", 0, nil
	case has(q, `thang`):
		return "month", 0, nil
	case has(q, `nam`) && !has(q, `viet nam`):
		return "year", 0, nil
	}
	return "month", 0, nil
}

// Parse port parse_admin_question.
func Parse(text string, now time.Time) Query {
	out := parse(text, now)
	if out.Intent == "revenue" || out.Intent == "overview" {
		out.ByPaymentStatus = has(foldText(text), `trang thai thanh toan`, `theo thanh toan`, `chua thanh toan`,
			`cho thanh toan`, `cong no`)
	}
	return out
}

func parse(text string, now time.Time) Query {
	q := foldText(text)
	if q == "" {
		return help()
	}
	if loc := combineRE.FindStringSubmatchIndex(q); loc != nil {
		firstPart, secondPart := q[:loc[0]], q[loc[2]:]
		first, second := parse(firstPart, now), parse(secondPart, now)
		set := map[string]bool{first.Intent: true, second.Intent: true}
		if len(set) == 2 && set["revenue"] && set["top_selling"] {
			revenue, sales, salesPart := first, second, secondPart
			if first.Intent != "revenue" {
				revenue, sales, salesPart = second, first, firstPart
			}
			if !has(salesPart, `hom`, `tuan`, `thang`, `quy`, `nam`) {
				sales.Period, sales.Offset = revenue.Period, revenue.Offset
			}
			revenue.Intent = "overview"
			revenue.Sales = &sales
			return revenue
		}
		return help()
	}
	var intent string
	switch {
	case has(q, `ban chay`, `chay nhat`, `ban nhieu`, `ban duoc nhieu`, `hot`,
		`(?:doanh so|doanh thu)\s+(?:tung\s+|cac\s+|theo\s+)?(?:san pham|mat hang|sp|sku)`):
		intent = "top_selling"
	case has(q, `sap het`, `het hang`, `it hang`, `can nhap`, `nhap them`, `thieu hang`):
		intent = "low_stock"
	case has(q, `ton kho`, `ton nhieu`, `hang ton`, `ton dong`, `ban cham`, `hang e`, `ban e`):
		intent = "overstock"
	case has(q, `top`):
		intent = "top_selling"
	case has(q, `doanh thu`, `doanh so`, `thu duoc`, `bao nhieu tien`, `revenue`):
		intent = "revenue"
	case has(q, `tong quan`, `bao cao`, `tinh hinh`, `tong ket`, `thong ke`):
		intent = "overview"
	default:
		return help()
	}
	main, compared, _ := strings.Cut(q, " so voi ")
	period, offset, err := periodRequest(main, now)
	if err != nil {
		return help()
	}
	var cmp *int
	if compared != "" {
		other, co, err := periodRequest(compared, now)
		if err != nil || (intent != "revenue" && intent != "overview") || other != period ||
			!has(compared, `hom`, `tuan`, `thang`, `quy`, `nam`) || co == offset {
			return help()
		}
		cmp = &co
	}
	limit := defaultLimit
	if m := limitRE.FindStringSubmatch(q); m != nil {
		v := m[1]
		if v == "" {
			v = m[2]
		}
		limit = atoi(v)
		if limit < 1 {
			limit = 1
		}
		if limit > maxLimit {
			limit = maxLimit
		}
	}
	skus := map[string]bool{}
	for _, s := range skuRE.FindAllString(q, -1) {
		skus[s] = true
	}
	if len(skus) > 1 || (len(skus) == 1 && intent != "overstock" && intent != "low_stock") {
		return help()
	}
	sku := ""
	for s := range skus {
		sku = strings.ToUpper(s)
	}
	return Query{Intent: intent, Period: period, Offset: offset, Limit: limit, ComparisonOffset: cmp, SKU: sku}
}

func foldText(text string) string { return catalog.FoldVietnamese(text) }

// PeriodRange trả [start, end) giờ Việt Nam và nhãn.
func PeriodRange(period string, now time.Time, offset int) (time.Time, time.Time, string) {
	local := now.In(VNTZ)
	day := time.Date(local.Year(), local.Month(), local.Day(), 0, 0, 0, 0, VNTZ)
	switch period {
	case "day":
		start := day.AddDate(0, 0, offset)
		return start, start.AddDate(0, 0, 1), "Ngày " + start.Format("02/01/2006")
	case "week":
		wd := (int(local.Weekday()) + 6) % 7
		start := day.AddDate(0, 0, -wd+7*offset)
		end := start.AddDate(0, 0, 7)
		return start, end, fmt.Sprintf("Tuần %s – %s", start.Format("02/01"), end.AddDate(0, 0, -1).Format("02/01/2006"))
	case "month":
		idx := local.Year()*12 + int(local.Month()) - 1 + offset
		start := time.Date(floorDiv(idx, 12), time.Month(floorMod(idx, 12)+1), 1, 0, 0, 0, 0, VNTZ)
		next := idx + 1
		end := time.Date(floorDiv(next, 12), time.Month(floorMod(next, 12)+1), 1, 0, 0, 0, 0, VNTZ)
		return start, end, "Tháng " + start.Format("01/2006")
	case "quarter":
		qi := local.Year()*4 + (int(local.Month())-1)/3 + offset
		start := time.Date(floorDiv(qi, 4), time.Month(floorMod(qi, 4)*3+1), 1, 0, 0, 0, 0, VNTZ)
		next := qi + 1
		end := time.Date(floorDiv(next, 4), time.Month(floorMod(next, 4)*3+1), 1, 0, 0, 0, 0, VNTZ)
		return start, end, fmt.Sprintf("Quý %d/%d", floorMod(qi, 4)+1, start.Year())
	}
	start := time.Date(local.Year()+offset, 1, 1, 0, 0, 0, 0, VNTZ)
	return start, start.AddDate(1, 0, 0), fmt.Sprintf("Năm %d", start.Year())
}

func floorDiv(a, b int) int { return int(math.Floor(float64(a) / float64(b))) }
func floorMod(a, b int) int { return a - floorDiv(a, b)*b }

// Order là cột đơn cần cho thống kê.
type Order struct {
	CreatedAt     time.Time
	PaymentStatus string
	OrderStatus   string
	Total         int64
	Discount      int64
	Items         []any
}

// Product là cột sản phẩm cần cho tồn kho.
type Product struct {
	SKU   string `json:"sku"`
	Name  string `json:"name"`
	Stock int64  `json:"stock"`
	Price int64  `json:"price"`
}

func revenueOrder(o Order) bool {
	return o.PaymentStatus == "paid" && o.OrderStatus != "cancelled" && o.OrderStatus != "refund_approved"
}

func ordersIn(orders []Order, start, end time.Time) []Order {
	var out []Order
	for _, o := range orders {
		if !o.CreatedAt.Before(start) && o.CreatedAt.Before(end) && revenueOrder(o) {
			out = append(out, o)
		}
	}
	return out
}

func vnd(n int64) string { return business.FormatVND(n) + "₫" }

func changePct(cur, prev int64) *float64 {
	if prev <= 0 {
		return nil
	}
	v, _ := strconv.ParseFloat(strconv.FormatFloat(float64(cur-prev)*100/float64(prev), 'f', 1, 64), 64)
	return &v
}

var previousName = map[string]string{"day": "hôm trước", "week": "tuần trước", "month": "tháng trước",
	"quarter": "quý trước", "year": "năm trước"}

func changeText(change *float64, prevName string) string {
	if change == nil {
		return "chưa có doanh thu " + prevName + " để so sánh"
	}
	if *change == 0 {
		return "bằng " + prevName
	}
	verb := "tăng"
	if *change < 0 {
		verb = "giảm"
	}
	pct := strings.ReplaceAll(strconv.FormatFloat(math.Abs(*change), 'f', 1, 64), ".", ",")
	return fmt.Sprintf("%s %s%% so với %s", verb, pct, prevName)
}

// Point là một cột biểu đồ.
type Point struct {
	Label string `json:"label"`
	Value int64  `json:"value"`
}

func series(period string, start, end time.Time, orders []Order) []Point {
	if period == "day" {
		return []Point{}
	}
	var keys []string
	buckets := map[string]int64{}
	var keyOf func(time.Time) string
	if period == "week" || period == "month" {
		for c := start; c.Before(end); c = c.AddDate(0, 0, 1) {
			k := c.Format("02/01")
			keys, buckets[k] = append(keys, k), 0
		}
		keyOf = func(t time.Time) string { return t.In(VNTZ).Format("02/01") }
	} else {
		for c := start; c.Before(end); c = c.AddDate(0, 1, 0) {
			k := fmt.Sprintf("T%d", int(c.Month()))
			keys, buckets[k] = append(keys, k), 0
		}
		keyOf = func(t time.Time) string { return fmt.Sprintf("T%d", int(t.In(VNTZ).Month())) }
	}
	for _, o := range orders {
		if k := keyOf(o.CreatedAt); hasKey(buckets, k) {
			buckets[k] += o.Total
		}
	}
	out := make([]Point, len(keys))
	for i, k := range keys {
		out[i] = Point{k, buckets[k]}
	}
	return out
}

func hasKey(m map[string]int64, k string) bool { _, ok := m[k]; return ok }

type sale struct {
	SKU, Name    string
	Qty, Revenue int64
	order        int
}

func salesBySKU(orders []Order) map[string]*sale {
	stats := map[string]*sale{}
	for _, o := range orders {
		for _, it := range o.Items {
			m, ok := it.(map[string]any)
			if !ok {
				continue
			}
			sku := strings.ToUpper(business.PyStrip(strOr(m["sku"])))
			qty, okQ := business.StrictInt(m["qty"])
			if sku == "" || !okQ || qty <= 0 {
				continue
			}
			e, ok := stats[sku]
			if !ok {
				name := strOr(m["name"])
				if name == "" {
					name = sku
				}
				e = &sale{SKU: sku, Name: name, order: len(stats)}
				stats[sku] = e
			}
			e.Qty += qty
			if lt, ok := business.StrictInt(m["line_total"]); ok {
				e.Revenue += lt
			}
		}
	}
	return stats
}

func strOr(v any) string {
	if !store.Truthy(v) {
		return ""
	}
	return business.PyStr(v)
}

// Answer là kết quả trả lời (AdminAnswer).
type Answer struct {
	Intent      string           `json:"intent"`
	Answer      string           `json:"answer"`
	Period      *string          `json:"period"`
	PeriodLabel *string          `json:"period_label"`
	Metrics     []map[string]any `json:"metrics"`
	Table       map[string]any   `json:"table"`
	Series      []Point          `json:"series"`
	Suggestions []string         `json:"suggestions"`
}

func newAnswer(intent, text string) Answer {
	return Answer{Intent: intent, Answer: text, Metrics: []map[string]any{}, Series: []Point{}, Suggestions: Suggestions}
}

func sp(s string) *string { return &s }

func comparisonOffset(q Query) int {
	if q.ComparisonOffset != nil {
		return *q.ComparisonOffset
	}
	return q.Offset - 1
}

func answerRevenue(orders []Order, q Query, now time.Time) Answer {
	start, end, label := PeriodRange(q.Period, now, q.Offset)
	ps, pe, prevLabel := PeriodRange(q.Period, now, comparisonOffset(q))
	cur, prev := ordersIn(orders, start, end), ordersIn(orders, ps, pe)
	var revenue, prevRevenue, discount int64
	for _, o := range cur {
		revenue += o.Total
		discount += o.Discount
	}
	for _, o := range prev {
		prevRevenue += o.Total
	}
	count := int64(len(cur))
	var avg int64
	if count > 0 {
		avg = revenue / count
	}
	change := changePct(revenue, prevRevenue)
	prevName := previousName[q.Period]
	if q.Offset != 0 || q.ComparisonOffset != nil {
		prevName = strings.ToLower(prevLabel)
	}
	cmpLabel := "Kỳ trước"
	if q.ComparisonOffset != nil {
		cmpLabel = "Kỳ đối chiếu"
	}
	text := label + " chưa có đơn nào đã thanh toán."
	if count > 0 {
		text = fmt.Sprintf("Doanh thu %s đạt **%s** từ %d đơn đã thanh toán (giá trị trung bình %s/đơn), %s.",
			strings.ToLower(label), vnd(revenue), count, vnd(avg), changeText(change, prevName))
	}
	a := newAnswer("revenue", text)
	a.Period, a.PeriodLabel = sp(q.Period), sp(label)
	var ch any
	if change != nil {
		ch = *change
	}
	a.Metrics = []map[string]any{
		{"label": "Doanh thu", "value": revenue, "unit": "vnd", "change_pct": ch},
		{"label": "Đơn đã thanh toán", "value": count, "unit": "count", "change_pct": nil},
		{"label": "Giá trị TB/đơn", "value": avg, "unit": "vnd", "change_pct": nil},
		{"label": "Đã chiết khấu", "value": discount, "unit": "vnd", "change_pct": nil},
		{"label": cmpLabel + " · " + prevLabel, "value": prevRevenue, "unit": "vnd", "change_pct": nil},
	}
	a.Series = series(q.Period, start, end, cur)
	if q.ByPaymentStatus {
		addPaymentStatusBreakdown(&a, orders, start, end, label)
	}
	return a
}

// addPaymentStatusBreakdown thêm bảng/metric tách giá trị đơn trong kỳ theo trạng thái thanh toán
// (bỏ đơn đã hủy/hoàn, giống cách tính doanh thu).
func addPaymentStatusBreakdown(a *Answer, orders []Order, start, end time.Time, label string) {
	groups := []struct{ key, name string }{{"paid", "Đã thanh toán"}, {"pending", "Chờ thanh toán"}, {"review_required", "Chờ rà soát"}}
	count, sum := map[string]int{}, map[string]int64{}
	for _, o := range orders {
		if o.CreatedAt.Before(start) || !o.CreatedAt.Before(end) || o.OrderStatus == "cancelled" || o.OrderStatus == "refund_approved" {
			continue
		}
		k := o.PaymentStatus
		if k != "paid" && k != "review_required" {
			k = "pending"
		}
		count[k]++
		sum[k] += o.Total
	}
	rows := make([]any, len(groups))
	for i, g := range groups {
		rows[i] = []any{g.name, count[g.key], vnd(sum[g.key])}
	}
	a.Table = map[string]any{"columns": []string{"Trạng thái thanh toán", "Số đơn", "Giá trị đơn"}, "rows": rows}
	a.Metrics = append(a.Metrics,
		map[string]any{"label": "Chờ thanh toán", "value": sum["pending"], "unit": "vnd", "change_pct": nil},
		map[string]any{"label": "Chờ rà soát", "value": sum["review_required"], "unit": "vnd", "change_pct": nil})
	a.Answer += fmt.Sprintf(" Theo trạng thái thanh toán %s: đã thanh toán %d đơn (%s), chờ thanh toán %d đơn (%s), chờ rà soát %d đơn (%s).",
		strings.ToLower(label), count["paid"], vnd(sum["paid"]), count["pending"], vnd(sum["pending"]),
		count["review_required"], vnd(sum["review_required"]))
}

func answerTopSelling(orders []Order, q Query, now time.Time) Answer {
	start, end, label := PeriodRange(q.Period, now, q.Offset)
	var ranked []*sale
	for _, s := range salesBySKU(ordersIn(orders, start, end)) {
		ranked = append(ranked, s)
	}
	sort.Slice(ranked, func(i, j int) bool {
		a, b := ranked[i], ranked[j]
		if a.Qty != b.Qty {
			return a.Qty > b.Qty
		}
		if a.Revenue != b.Revenue {
			return a.Revenue > b.Revenue
		}
		return a.SKU < b.SKU
	})
	if len(ranked) > q.Limit {
		ranked = ranked[:q.Limit]
	}
	if len(ranked) == 0 {
		a := newAnswer("top_selling", label+" chưa có sản phẩm nào được bán.")
		a.Period, a.PeriodLabel = sp(q.Period), sp(label)
		return a
	}
	best := ranked[0]
	a := newAnswer("top_selling", fmt.Sprintf("Top %d sản phẩm bán chạy %s: dẫn đầu là **%s** (%s) với %d sản phẩm, giá trị bán trước chiết khấu %s.",
		len(ranked), strings.ToLower(label), best.Name, best.SKU, best.Qty, vnd(best.Revenue)))
	a.Period, a.PeriodLabel = sp(q.Period), sp(label)
	rows := make([]any, len(ranked))
	for i, e := range ranked {
		rows[i] = []any{i + 1, e.SKU, e.Name, e.Qty, vnd(e.Revenue)}
		a.Series = append(a.Series, Point{e.SKU, e.Qty})
	}
	a.Table = map[string]any{"columns": []string{"#", "SKU", "Sản phẩm", "Đã bán", "Giá trị trước chiết khấu"}, "rows": rows}
	return a
}

// StockWindow là 30 ngày gần nhất.
func StockWindow(now time.Time) (time.Time, time.Time) {
	return now.AddDate(0, 0, -overstockLookbackDays), now
}

type stockRow struct {
	SKU, Name          string
	Stock, Sold, Value int64
}

func answerStock(products []Product, orders []Order, q Query, now time.Time) Answer {
	ws, we := StockWindow(now)
	sold := salesBySKU(ordersIn(orders, ws, we))
	var rows []stockRow
	for _, p := range products {
		sku := strings.ToUpper(p.SKU)
		if q.SKU != "" && sku != q.SKU {
			continue
		}
		var s int64
		if e, ok := sold[sku]; ok {
			s = e.Qty
		}
		rows = append(rows, stockRow{sku, p.Name, p.Stock, s, p.Stock * p.Price})
	}
	var picked []stockRow
	var text, label string
	switch {
	case q.SKU != "":
		picked = rows
		if len(rows) > 0 {
			text = fmt.Sprintf("**%s** (%s) hiện còn %d sản phẩm, bán %d trong 30 ngày qua.", rows[0].Name, q.SKU, rows[0].Stock, rows[0].Sold)
		} else {
			text = fmt.Sprintf("Không tìm thấy mã %s trong danh mục.", q.SKU)
		}
		label = "Tồn kho · " + q.SKU
	case q.Intent == "low_stock":
		var low []stockRow
		out := 0
		for _, r := range rows {
			if r.Stock <= LowStockThreshold {
				low = append(low, r)
			}
			if r.Stock <= 0 {
				out++
			}
		}
		lowCount := len(low)
		sort.SliceStable(low, func(i, j int) bool {
			if low[i].Stock != low[j].Stock {
				return low[i].Stock < low[j].Stock
			}
			if low[i].Sold != low[j].Sold {
				return low[i].Sold > low[j].Sold
			}
			return low[i].SKU < low[j].SKU
		})
		if len(low) > q.Limit {
			low = low[:q.Limit]
		}
		picked = low
		text = "Kho đang ổn: chưa có mã nào sắp hết hàng."
		if len(picked) > 0 {
			text = fmt.Sprintf("Có %d mã còn từ %d sản phẩm trở xuống, trong đó %d mã đã hết hàng. Nên ưu tiên nhập các mã bán được nhiều trong 30 ngày qua.",
				lowCount, LowStockThreshold, out)
		}
		label = fmt.Sprintf("Còn ≤ %d sản phẩm", LowStockThreshold)
	default:
		all := append([]stockRow{}, rows...)
		var totalValue int64
		for _, r := range rows {
			totalValue += r.Value
		}
		sort.SliceStable(all, func(i, j int) bool {
			if all[i].Stock != all[j].Stock {
				return all[i].Stock > all[j].Stock
			}
			if all[i].Sold != all[j].Sold {
				return all[i].Sold < all[j].Sold
			}
			return all[i].SKU < all[j].SKU
		})
		if len(all) > q.Limit {
			all = all[:q.Limit]
		}
		picked = all
		text = "Chưa có dữ liệu tồn kho."
		if len(picked) > 0 {
			top := picked[0]
			text = fmt.Sprintf("Tồn kho nhiều nhất là **%s** (%s) với %d sản phẩm, bán %d trong 30 ngày qua. Tổng giá trị hàng tồn theo giá bán là %s.",
				top.Name, top.SKU, top.Stock, top.Sold, vnd(totalValue))
		}
		label = "Tồn kho hiện tại · bán 30 ngày qua"
	}
	a := newAnswer(q.Intent, text)
	a.PeriodLabel = sp(label)
	rowsOut := make([]any, len(picked))
	for i, r := range picked {
		rowsOut[i] = []any{r.SKU, r.Name, r.Stock, r.Sold, vnd(r.Value)}
		a.Series = append(a.Series, Point{r.SKU, r.Stock})
	}
	a.Table = map[string]any{"columns": []string{"SKU", "Sản phẩm", "Tồn kho", "Bán 30 ngày", "Giá trị tồn"}, "rows": rowsOut}
	return a
}

// NeedsStock port needs_stock.
func NeedsStock(q Query) bool {
	return q.Intent == "overstock" || q.Intent == "low_stock" || (q.Intent == "overview" && q.Sales == nil)
}

// NeedsItems trả true khi thống kê cần giải mã cột items JSONB của orders (top_selling, stock, overview).
func NeedsItems(q Query) bool {
	return q.Intent != "revenue" && q.Intent != "help"
}

// Windows port order_windows (khử trùng, giữ thứ tự).
func Windows(q Query, now time.Time) [][2]time.Time {
	var out [][2]time.Time
	add := func(a, b time.Time) {
		for _, w := range out {
			if w[0].Equal(a) && w[1].Equal(b) {
				return
			}
		}
		out = append(out, [2]time.Time{a, b})
	}
	if q.Intent == "revenue" || q.Intent == "top_selling" || q.Intent == "overview" {
		s, e, _ := PeriodRange(q.Period, now, q.Offset)
		add(s, e)
	}
	if q.Intent == "revenue" || q.Intent == "overview" {
		s, e, _ := PeriodRange(q.Period, now, comparisonOffset(q))
		add(s, e)
	}
	if q.Sales != nil {
		s, e, _ := PeriodRange(q.Sales.Period, now, q.Sales.Offset)
		add(s, e)
	}
	if NeedsStock(q) {
		add(StockWindow(now))
	}
	return out
}

// AnswerQuery port answer_query.
func AnswerQuery(q Query, orders []Order, products []Product, now time.Time) Answer {
	switch q.Intent {
	case "revenue":
		return answerRevenue(orders, q, now)
	case "top_selling":
		return answerTopSelling(orders, q, now)
	case "overstock", "low_stock":
		return answerStock(products, orders, q, now)
	case "overview":
		rev := answerRevenue(orders, q, now)
		sales := Query{Intent: "top_selling", Period: q.Period, Offset: q.Offset, Limit: 3}
		if q.Sales != nil {
			sales = *q.Sales
		}
		top := answerTopSelling(orders, sales, now)
		msgs := []string{rev.Answer, top.Answer}
		if NeedsStock(q) {
			msgs = append(msgs, answerStock(products, orders, Query{Intent: "low_stock", Period: "month", Limit: 3}, now).Answer)
		}
		a := newAnswer("overview", strings.Join(msgs, "\n\n"))
		a.Period, a.PeriodLabel, a.Metrics, a.Table, a.Series = sp(q.Period), rev.PeriodLabel, rev.Metrics, top.Table, rev.Series
		return a
	}
	return newAnswer("help", "Em là trợ lý số liệu của shop. Anh/chị có thể hỏi doanh thu theo ngày, tuần, tháng, "+
		"quý, năm (kèm so sánh kỳ trước), sản phẩm bán chạy, hàng tồn kho nhiều hoặc mã sắp "+
		"hết hàng. Hãy ghi rõ kỳ cần xem hoặc mã SKU. Ví dụ: \"Doanh thu quý này\" "+
		"hay \"Top 5 bán chạy tháng trước\".")
}
