package agent

import (
	"fmt"
	"regexp"
	"strconv"
	"strings"
	"unicode"

	"github.com/cloudwego/eino/schema"
	"golang.org/x/text/unicode/norm"

	"techdesk.local/be/internal/business"
	"techdesk.local/be/internal/catalog"
	"techdesk.local/be/internal/guardrails"
	"techdesk.local/be/internal/orders"
	"techdesk.local/be/internal/pyre"
	"techdesk.local/be/internal/store"
)

// Port các hàm thuần của be/app/agent/graph.py dùng cho xác nhận chốt đơn 2 bước.

const GuardrailFallbackText = "Dạ em xin phép kiểm tra lại thông tin chính xác rồi phản hồi anh/chị ngay ạ."

func isRealHuman(m *schema.Message) bool {
	return m.Role == schema.User && !strings.HasPrefix(MessageText(m), "[HỆ THỐNG")
}

func isDeliveredReply(msgs []*schema.Message, idx int) bool {
	if idx < 0 || idx+1 >= len(msgs) {
		return false
	}
	m := msgs[idx]
	if m.Role != schema.Assistant || len(m.ToolCalls) > 0 {
		return false
	}
	text := strings.TrimSpace(MessageText(m))
	return text != "" && text != GuardrailFallbackText && isRealHuman(msgs[idx+1])
}

var phoneStripRE = regexp.MustCompile(`[\s.\-()]`)

func replyContainsPhone(reply, phone string) bool {
	compact := phoneStripRE.ReplaceAllString(reply, "")
	return strings.Contains(compact, phone) || strings.Contains(compact, "84"+phone[1:])
}

// FoldText port _fold_text (không gộp khoảng trắng).
func FoldText(text string) string {
	lowered := strings.ReplaceAll(strings.ToLower(business.PyStrip(text)), "đ", "d")
	var b strings.Builder
	for _, r := range norm.NFD.String(lowered) {
		if !unicode.Is(unicode.Mn, r) {
			b.WriteRune(r)
		}
	}
	return b.String()
}

var digitsSepRE = regexp.MustCompile(`[.,]`)

func containsStandaloneDigits(haystack, needle string) bool {
	if needle == "" {
		return false
	}
	for offset := 0; offset <= len(haystack)-len(needle); {
		idx := strings.Index(haystack[offset:], needle)
		if idx < 0 {
			return false
		}
		pos := offset + idx
		leftOK := pos == 0 || haystack[pos-1] < '0' || haystack[pos-1] > '9'
		rightPos := pos + len(needle)
		rightOK := rightPos == len(haystack) || haystack[rightPos] < '0' || haystack[rightPos] > '9'
		if leftOK && rightOK {
			return true
		}
		offset = pos + 1
	}
	return false
}

func isASCIIWordByte(b byte) bool {
	return (b >= 'a' && b <= 'z') || (b >= 'A' && b <= 'Z') || (b >= '0' && b <= '9') || b == '_'
}

func containsWholeASCIIWords(haystack, phrase string) bool {
	if phrase == "" {
		return false
	}
	for offset := 0; offset <= len(haystack)-len(phrase); {
		idx := strings.Index(haystack[offset:], phrase)
		if idx < 0 {
			return false
		}
		pos := offset + idx
		leftOK := pos == 0 || !isASCIIWordByte(haystack[pos-1])
		rightPos := pos + len(phrase)
		rightOK := rightPos == len(haystack) || !isASCIIWordByte(haystack[rightPos])
		if leftOK && rightOK {
			return true
		}
		offset = pos + 1
	}
	return false
}

func summaryContainsTotal(summary string, total *int64) bool {
	if total == nil || *total <= 0 {
		return true
	}
	digits := digitsSepRE.ReplaceAllString(summary, "")
	return containsStandaloneDigits(digits, strconv.FormatInt(*total, 10))
}

var addressStopwords = map[string]bool{"so": true, "duong": true, "phuong": true, "p": true, "quan": true, "q": true,
	"tp": true, "thanh": true, "pho": true, "vn": true, "viet": true, "nam": true, "tang": true, "toa": true,
	"nha": true, "ngo": true, "hem": true}

var (
	cityHCM      = pyre.MustCompile(`\b(?:tp\.?\s*hcm|tphcm|hcm)\b`, false)
	cityHN       = pyre.MustCompile(`\bhn\b`, false)
	districtRE   = pyre.MustCompile(`\bq\.?\s*(\d+)\b`, false)
	wardRE       = pyre.MustCompile(`\bp\.?\s*(\d+)\b`, false)
	alnumTokenRE = regexp.MustCompile(`[a-z0-9]+`)
	lowerDongRE  = pyre.MustCompile(`(?<!\d)(?:\d{1,3}(?:[.,]\d{3})+|\d{4,})\s*đồng(?![A-Za-z0-9_])`, false)
)

func normalizeCityAliases(folded string, tr *pyre.Tracker) string {
	t := cityHCM.SubStringTracked(folded, "ho chi minh", tr)
	t = cityHN.SubStringTracked(t, "ha noi", tr)
	t = districtRE.SubTracked(t, func(m pyre.Match) string { g, _ := m.Group(1); return "quan " + g }, tr)
	return wardRE.SubTracked(t, func(m pyre.Match) string { g, _ := m.Group(1); return "phuong " + g }, tr)
}

func summaryMatchesName(summaryFolded, rawName string) bool {
	tokens := alnumTokenRE.FindAllString(FoldText(rawName), -1)
	if len(tokens) == 0 {
		return true
	}
	words := strings.Join(alnumTokenRE.FindAllString(summaryFolded, -1), " ")
	return containsWholeASCIIWords(words, strings.Join(tokens, " "))
}

// stripCurrencyAmounts bỏ số tiền khỏi bản tóm tắt để giá không giả làm số nhà. Regex quá giờ được
// ghi vào tr: người gọi phải coi đó là "không khớp" (fail-closed) vì giá có thể còn sót lại.
func stripCurrencyAmounts(summary string, tr *pyre.Tracker) string {
	cleaned := guardrails.AmountRE.SubTracked(summary, func(m pyre.Match) string {
		if guardrails.IsNonCurrencyAddressTokenTracked(summary, m, tr) {
			return m.Text
		}
		return " "
	}, tr)
	return lowerDongRE.SubStringTracked(cleaned, " ", tr)
}

func isDigits(s string) bool {
	for _, r := range s {
		if r < '0' || r > '9' {
			return false
		}
	}
	return s != ""
}

func summaryMatchesAddress(summary, rawAddress string, tr *pyre.Tracker) bool {
	sNorm := normalizeCityAliases(FoldText(stripCurrencyAmounts(summary, tr)), tr)
	aNorm := normalizeCityAliases(FoldText(rawAddress), tr)
	if tr.Err() != nil {
		return false
	}
	tokens := alnumTokenRE.FindAllString(aNorm, -1)
	if len(tokens) == 0 {
		return true
	}
	var nums, words []string
	for _, t := range tokens {
		if isDigits(t) {
			nums = append(nums, t)
		} else if !addressStopwords[t] {
			words = append(words, t)
		}
	}
	for _, n := range nums {
		if !containsStandaloneDigits(sNorm, n) {
			return false
		}
	}
	if len(words) == 0 {
		return len(nums) > 0
	}
	matched := 0
	for _, w := range words {
		if containsWholeASCIIWords(sNorm, w) {
			matched++
		}
	}
	need := len(words)
	if len(words) > 4 {
		need = (len(words)*4 + 4) / 5
		if need < 1 {
			need = 1
		}
	}
	return matched >= need
}

var (
	negQR    = pyre.MustCompile(`\b(?:khong|ko)\s+(?:can\s+)?(?:quet\s+)?(?:ma\s+)?(?:viet)?qr\b`, false)
	codRE    = pyre.MustCompile(`\b(?:cod|tien\s+mat|thanh\s+toan\s+khi\s+nhan\s+hang|tra\s+tien\s+khi\s+nhan\s+hang|thu\s+ho)\b`, false)
	instRE   = pyre.MustCompile(`\b(?:tra\s+gop|installment|ky\s+han)\b|/thang`, false)
	vietqrRE = pyre.MustCompile(`\b(?:vietqr|chuyen\s+khoan|quet\s+(?:ma\s+)?qr|ma\s+qr)\b`, false)
)

func summaryMatchesPayment(folded, method string, tr *pyre.Tracker) bool {
	cleaned := negQR.SubStringTracked(folded, " ", tr)
	switch method {
	case "cod":
		return codRE.SearchTracked(cleaned, tr)
	case "installment":
		return instRE.SearchTracked(cleaned, tr)
	case "vietqr":
		return vietqrRE.SearchTracked(cleaned, tr)
	}
	return false
}

// coerceItem port _coerce_item_dict: qty chuỗi số → int.
func coerceItem(raw any) map[string]any {
	m, _ := raw.(map[string]any)
	out := map[string]any{}
	for k, v := range m {
		out[k] = v
	}
	if s, ok := out["qty"].(string); ok && isDigits(strings.TrimSpace(s)) {
		n, _ := strconv.ParseInt(strings.TrimSpace(s), 10, 64)
		out["qty"] = n
	}
	return out
}

func isUnlinkedDiscountRequest(args map[string]any) bool {
	kind, ok := args["kind"].(string)
	if !ok || business.PyStrip(business.PyStr(valueOr(args["order_code"], ""))) != "" {
		return false
	}
	return business.NormalizeApprovalKind(kind) == "b2b_discount"
}

// Record là một lần gọi tool trong phiên (tool_records của LangGraph).
type Record struct {
	TurnID     string         `json:"turn_id"`
	ToolCallID string         `json:"tool_call_id"`
	Name       string         `json:"name"`
	OK         bool           `json:"ok"`
	Output     map[string]any `json:"output"`
}

func listMaps(v any) ([]map[string]any, bool) {
	l, ok := v.([]any)
	if !ok {
		return nil, false
	}
	out := make([]map[string]any, 0, len(l))
	for _, x := range l {
		m, ok := x.(map[string]any)
		if !ok {
			return nil, false
		}
		out = append(out, m)
	}
	return out, true
}

func latestDraftItems(records []Record) []map[string]any {
	for i := len(records) - 1; i >= 0; i-- {
		r := records[i]
		if r.Name == "create_order_with_qr" && r.OK {
			break
		}
		if r.Name != "calculate_quote" {
			continue
		}
		if !r.OK || store.Truthy(r.Output["warnings"]) {
			break
		}
		lines, ok := listMaps(r.Output["lines"])
		if !ok {
			break
		}
		items, err := orders.AggregateItems(lines)
		if err != nil {
			break
		}
		return items
	}
	return nil
}

func hasPreviousDraftDiscount(records []Record, turnID string) bool {
	for i := len(records) - 1; i >= 0; i-- {
		r := records[i]
		if r.Name == "create_order_with_qr" && r.OK {
			return false
		}
		if r.TurnID != turnID && r.Name == "request_owner_approval" && r.OK {
			if ap, ok := r.Output["approval"].(map[string]any); ok && ap["approval_kind"] == "b2b_discount" && !store.Truthy(ap["order_code"]) {
				return true
			}
		}
	}
	return false
}

func itemsMap(items []map[string]any) map[string]int64 {
	out := map[string]int64{}
	for _, it := range items {
		n, _ := business.StrictInt(it["qty"])
		out[it["sku"].(string)] = n
	}
	return out
}

func sameMap(a, b map[string]int64) bool {
	if len(a) != len(b) {
		return false
	}
	for k, v := range a {
		if b[k] != v {
			return false
		}
	}
	return true
}

// confirmedQuote là (tổng tiền đã xác nhận, mã duyệt) hoặc nil.
type confirmedQuote struct {
	Total        *int64
	ApprovalCode string
}

// getConfirmedPriorQuote port _get_confirmed_prior_quote: xác nhận 2 bước ở tầng điều phối.
func getConfirmedPriorQuote(msgs []*schema.Message, records []Record, turnID string, args map[string]any) *confirmedQuote {
	var tr pyre.Tracker
	lastUser := -1
	for i := len(msgs) - 1; i >= 0; i-- {
		if isRealHuman(msgs[i]) {
			lastUser = i
			break
		}
	}
	if lastUser <= 0 || !business.IsExplicitUserConfirmation(MessageText(msgs[lastUser])) {
		return nil
	}
	rawItems, ok := args["items"].([]any)
	if !ok || len(rawItems) == 0 {
		return nil
	}
	coerced := make([]map[string]any, len(rawItems))
	for i, it := range rawItems {
		if _, ok := it.(map[string]any); !ok {
			return nil
		}
		coerced[i] = coerceItem(it)
	}
	reqItems, err := orders.AggregateItems(coerced)
	if err != nil {
		return nil
	}
	reqMap := itemsMap(reqItems)
	rawMethod, _ := args["payment_method"].(string)
	method := "vietqr"
	if business.PyStrip(rawMethod) != "" {
		method = rawMethod
	}
	method = business.NormalizePaymentMethod(method)

	var priorQuote map[string]any
	priorQuoteCall := ""
	searchPrices := map[string]int64{}
	searchCalls := map[string]string{}
	for i := len(records) - 1; i >= 0; i-- {
		r := records[i]
		if r.TurnID == turnID {
			continue
		}
		if r.Name == "create_order_with_qr" && r.OK {
			break
		}
		if lines, ok := listMaps(r.Output["lines"]); r.Name == "calculate_quote" && r.OK && ok && len(lines) > 0 {
			qItems, err := orders.AggregateItems(lines)
			if err != nil || !sameMap(itemsMap(qItems), reqMap) {
				return nil
			}
			priorQuote = r.Output
			priorQuoteCall = r.ToolCallID
			break
		}
		if items, ok := r.Output["items"].([]any); r.Name == "search_products" && r.OK && ok {
			for _, it := range items {
				p, ok := it.(map[string]any)
				if !ok || !store.Truthy(p["sku"]) {
					continue
				}
				price, okP := business.StrictInt(p["price"])
				stock := int64(1)
				if s, ok := store.JSONInt(p["stock"]); ok {
					stock = s
				}
				if !okP || stock <= 0 {
					continue
				}
				key := strings.ToUpper(business.PyStrip(business.PyStr(p["sku"])))
				if _, seen := searchPrices[key]; !seen {
					searchPrices[key] = price
					if r.ToolCallID != "" {
						searchCalls[key] = r.ToolCallID
					}
				}
			}
		}
	}

	var expectedTotal *int64
	singleSKU := ""
	anchorCall := priorQuoteCall
	anchorTool := "calculate_quote"
	if priorQuote != nil {
		if method == "installment" {
			inst, ok := priorQuote["installment"].(map[string]any)
			reqMonths, okM := business.StrictInt(args["installment_months"])
			if _, isBool := args["installment_months"].(bool); isBool {
				okM = false
			}
			priorMonths, _ := store.JSONInt(inst["months"])
			if !ok || !okM || priorMonths != reqMonths {
				return nil
			}
		}
		if t, ok := business.StrictInt(priorQuote["total"]); ok {
			expectedTotal = &t
		}
	} else {
		if method == "installment" || len(reqItems) != 1 || reqMap[reqItems[0]["sku"].(string)] != 1 {
			return nil
		}
		singleSKU = reqItems[0]["sku"].(string)
		price, ok := searchPrices[singleSKU]
		if !ok {
			return nil
		}
		expectedTotal = &price
		anchorCall = searchCalls[singleSKU]
		anchorTool = "search_products"
	}

	anchorIdx := -1
	if anchorCall != "" {
		for i := lastUser - 1; i >= 0; i-- {
			if msgs[i].Role == schema.Tool && msgs[i].ToolCallID == anchorCall {
				anchorIdx = i
				break
			}
		}
	}
	if anchorIdx < 0 {
		for i := lastUser - 1; i >= 0; i-- {
			if msgs[i].Role == schema.Tool && msgs[i].ToolName == anchorTool {
				anchorIdx = i
				break
			}
		}
	}
	nextHuman := -1
	for i := anchorIdx + 1; i <= lastUser; i++ {
		if isRealHuman(msgs[i]) {
			nextHuman = i
			break
		}
	}
	if nextHuman <= 0 || !isDeliveredReply(msgs, nextHuman-1) {
		return nil
	}
	summaryIdx := lastUser - 1
	if !isDeliveredReply(msgs, summaryIdx) {
		return nil
	}
	summary := MessageText(msgs[summaryIdx])
	if !summaryContainsTotal(summary, expectedTotal) {
		return nil
	}
	if singleSKU != "" {
		mentioned := map[string]bool{}
		for _, s := range guardrails.SKURE.FindAllStringsTracked(summary, &tr) {
			mentioned[strings.ToUpper(s)] = true
		}
		if len(mentioned) != 1 || !mentioned[singleSKU] {
			return nil
		}
	}
	folded := FoldText(summary)
	if p, ok := args["phone"].(string); ok && business.PyStrip(p) != "" {
		if clean := business.NormalizeVNPhone(p); clean != "" && !replyContainsPhone(summary, clean) {
			return nil
		}
	}
	if n, ok := args["name"].(string); ok && business.PyStrip(n) != "" && !summaryMatchesName(folded, n) {
		return nil
	}
	if a, ok := args["address"].(string); ok && business.PyStrip(a) != "" && !summaryMatchesAddress(summary, a, &tr) {
		return nil
	}
	quoteHasInst := priorQuote != nil && priorQuote["installment"] != nil
	summaryInst := summaryMatchesPayment(folded, "installment", &tr)
	if business.PyStrip(rawMethod) != "" {
		if !summaryMatchesPayment(folded, method, &tr) {
			return nil
		}
		if method != "installment" && quoteHasInst && summaryInst {
			return nil
		}
	} else {
		if quoteHasInst || summaryInst || summaryMatchesPayment(folded, "cod", &tr) {
			return nil
		}
	}
	// Một số kiểm tra trên coi "không khớp" là được chốt (vd tóm tắt không nhắc trả góp/COD); regex quá giờ
	// trả "không khớp" nên phải chặn cả lượt để không tạo đơn khi chưa kiểm xong (fail-closed).
	if tr.Err() != nil {
		return nil
	}
	approval := ""
	if priorQuote != nil {
		if s, ok := priorQuote["approval_code"].(string); ok {
			approval = business.NormalizeApprovalCode(s)
		}
	}
	return &confirmedQuote{Total: expectedTotal, ApprovalCode: approval}
}

// ---- tra mã sản phẩm chính xác (catalog_lookup.py) ----

var (
	otherIntentRE = regexp.MustCompile(`\b(so sanh|thay the|tuong duong|tuong thich|dung voi|goi y|phu kien|mua kem|` +
		`kem theo|bao gia|tra gop|dat hang|dat mua|tao don|len don|chot|mua|` +
		`thanh toan|giam gia|chiet khau|bien lai|theo doi|tra cuu don|kiem tra don|` +
		`doi tra|doi san pham|hoan tien|` +
		`yeu cau bao hanh|gui bao hanh|can bao hanh|bi loi|don hang|ngan sach|` +
		`duoi|tren muc|` +
		// Báo lỗi/lập phiếu kèm mã SKU hoặc mã đơn là việc hậu mãi, không phải tra cứu sản phẩm.
		`phieu|loi phan cung|bao loi|bi hong|hu hong|chap chon|liet|khong nhan|khong hoat dong|dh-?\d{3,})\b`)
	lookupRE = regexp.MustCompile(`\b(thong tin|chi tiet|tu van|ma san pham|xem|tim|gioi thieu|hinh anh|` +
		`la (?:gi|san pham nao)|co gi|co khong|gia|bao nhieu|con hang|het hang|ton kho|` +
		`thong so|dac diem|bao hanh)\b`)
	barePrefixRE = regexp.MustCompile(`^(?:ma(?: san pham)?|sku|(?:hinh )?anh)\s*[: ]\s*`)
)

// RequestedProductSKU port requested_product_sku (đầu vào đã fold).
func RequestedProductSKU(folded string) string {
	clean := strings.TrimRight(business.PyStrip(folded), "?.!")
	bare := barePrefixRE.ReplaceAllString(clean, "")
	if sku := catalog.NormalizeProductSKU(bare); sku != "" {
		return sku
	}
	if otherIntentRE.MatchString(clean) || !lookupRE.MatchString(clean) {
		return ""
	}
	skus := catalog.ProductSKUsIn(clean)
	if len(skus) == 1 {
		return skus[0]
	}
	return ""
}

// exactCatalogReply port exact_catalog_reply.
func exactCatalogReply(sku string, result map[string]any, idGen func() string) *schema.Message {
	if result == nil {
		return toolCallMsg(idGen(), "search_products", map[string]any{"query": sku})
	}
	if ok, _ := result["ok"].(bool); !ok {
		return schema.AssistantMessage("Dạ em chưa tra cứu được sản phẩm lúc này, anh/chị thử lại nhé.", nil)
	}
	var item map[string]any
	if items, ok := result["items"].([]any); ok {
		for _, it := range items {
			if m, ok := it.(map[string]any); ok && m["sku"] == sku {
				item = m
				break
			}
		}
	}
	if item == nil {
		return schema.AssistantMessage("Dạ em chưa tìm thấy mã sản phẩm anh/chị vừa hỏi. Anh/chị kiểm tra lại mã nhé.", nil)
	}
	price, _ := store.JSONInt(item["price"])
	stock, _ := store.JSONInt(item["stock"])
	avail := "Tạm hết hàng"
	if stock > 0 {
		avail = fmt.Sprintf("Còn %d sản phẩm", stock)
	}
	lines := []string{fmt.Sprintf("**%v (%s)**", item["name"], sku), fmt.Sprintf("Giá bán: **%s₫**", business.FormatVND(price)),
		"Tồn kho: " + avail}
	if wm, ok := store.JSONInt(item["warranty_months"]); ok && wm != 0 {
		lines = append(lines, fmt.Sprintf("Bảo hành: %d tháng", wm))
	}
	if desc, ok := item["description"].(string); ok && desc != "" {
		other := false
		for _, s := range catalog.ProductSKUsIn(desc) {
			if s != sku {
				other = true
			}
		}
		if !other {
			lines = append(lines, desc)
		}
	}
	return schema.AssistantMessage(strings.Join(lines, "\n\n"), nil)
}
