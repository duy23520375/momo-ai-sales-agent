// Package guardrails port be/app/guardrails/checks.py: 5 chốt kiểm duyệt câu trả lời (số tiền,
// SKU, SĐT, khẳng định hành động, biên lai) dựa trên kết quả tool của lượt/phiên.
package guardrails

import (
	"encoding/json"
	"fmt"
	"math"
	"strconv"
	"strings"

	"techdesk.local/be/internal/business"
	"techdesk.local/be/internal/pyre"
)

// cuMillion là tiếng lóng "củ" = triệu đồng; loại trừ "củ sạc/nguồn/cắm/adapter" là tên phụ kiện.
const cuMillion = `củ(?!\s*(?:sạc|nguồn|cắm|adapter|chuyển))`

var (
	AmountRE           = pyre.MustCompile(`(?<!\d)(\d{1,3}(?:[.,]\d{3})+|\d{4,})\s*(?:đồng|vnđ|vnd|đ|₫)(?![A-Za-zÀ-ỹ0-9_])`, true)
	capStreetAfterDong = pyre.MustCompile(`^\s+[A-ZĐÀÁẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬÈÉẺẼẸÊẾỀỂỄỆÌÍỈĨỊÒÓỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÙÚỦŨỤƯỨỪỬỮỰỲÝỶỸỴ]`, false)
	streetAbbrevD      = pyre.MustCompile(`\s+Đ$`, false)
	phoneCandidateRE   = pyre.MustCompile(`(?<!\d)(?:\+?84|0)[.\-\s()]*(?:3|5|7|8|9)(?:[.\-\s()]*\d){8}(?!\d)`, false)
	millionRE          = pyre.MustCompile(`(?<![\dA-Za-zÀ-ỹ])(?:(\d{1,3})\s*(?:triệu|tr|`+cuMillion+`)\s*(\d{1,2})|(\d+(?:[.,]\d+)?)\s*(?:triệu|tr|`+cuMillion+`)(?:\s+(rưỡi))?)(?![\dA-Za-zÀ-ỹ])`, true)
	thousandRE         = pyre.MustCompile(`(?<![\dA-Za-zÀ-ỹ])(\d+(?:[.,]\d+)?)\s*(k|nghìn|ngàn|cành)(?![A-Za-zÀ-ỹ0-9_])`, true)
	budgetPrefixClean  = pyre.MustCompile(`\b(?:tầm|mức|khoảng|ngân\s+sách|dưới|trên|quanh)\s+giá\b`, true)
	budgetDelimiter    = pyre.MustCompile(`(?:,|\b(?:hơn|dưới|trên|vượt|so\s+với|ngân\s+sách|tầm|khoảng)\b)`, true)
	priceKeyword       = pyre.MustCompile(`\b(?:giá|giảm\s+(?:còn|xuống)|khuyến\s+mãi|ưu\s+đãi|tổng(?:\s+(?:đơn|tiền|cộng|thanh\s+toán))?|thành\s+tiền|tạm\s+tính|góp|mỗi\s+(?:tháng|kỳ))\b`, true)
	SKURE              = pyre.MustCompile(`\b[A-Za-z]{2,4}-\d{3}\b`, false)
	CodeRE             = pyre.MustCompile(`\b(?:DH|BH|AP)-\d{4,}\b`, true)
	orderClaimRE       = pyre.MustCompile(`đã\s+(?:tạo|lên|chốt)\s+đơn`, true)
	ticketClaimRE      = pyre.MustCompile(`đã\s+(?:tạo|mở|ghi\s+nhận)\s+phiếu`, true)
	paymentClaimRE     = pyre.MustCompile(`(?:đã\s+nhận\s+được|đã\s+xác\s+nhận)\s+thanh\s+toán|thanh\s+toán\s+thành\s+công`+
		`|đã\s+nhận\s+(?:(?:được|đủ)\s+){1,3}(?:tiền|chuyển\s+khoản|khoản|thanh\s+toán`+
		`|\d[\d.,]*\s*(?:đồng|đ|₫|vnđ|vnd|k|nghìn|ngàn|triệu|tr)(?![A-Za-zÀ-ỹ0-9_]))`+
		`|tiền\s+đã\s+về`, true)
	claimQualifierRE  = pyre.MustCompile(`\b(?:chưa|khi|nếu|lúc|hễ)\b`, true)
	clauseSplit       = pyre.MustCompile(`[.,;:!?\n]`, false)
	budgetClauseSplit = pyre.MustCompile(`[.;:!?\n()]`, false)
	receiptValidClaim = pyre.MustCompile(`(?:biên\s+lai|bill|giao\s+dịch)\s+(?:đã\s+)?hợp\s+lệ`, true)
	receiptNegation   = pyre.MustCompile(`\b(?:chưa|không|chờ|nghi|trùng|lệch|sai)\b`, true)
	nonSKUPrefixes    = map[string]bool{"TU": true, "SO": true, "MA": true, "CA": true, "DO": true, "LA": true, "VA": true, "CO": true}
	ignoredGroundKeys = map[string]bool{"url": true, "vietqr_url": true, "image_url": true, "bank_id": true,
		"account_no": true, "account_name": true, "warnings": true, "error": true, "risk_reason": true}
)

// Violation là một vi phạm kèm gợi ý sửa cho lần thử lại.
type Violation struct{ Code, Hint string }

// ToolRecord là kết quả một lần gọi tool.
type ToolRecord struct {
	Name   string
	OK     bool
	Output map[string]any
}

func isNonCurrencyAddressTokenTracked(full string, m pyre.Match, tr *pyre.Tracker) bool {
	runes := []rune(full)
	if streetAbbrevD.SearchTracked(m.Text, tr) && m.End < len(runes) && runes[m.End] == '.' {
		return true
	}
	if strings.HasSuffix(m.Text, "Đồng") && capStreetAfterDong.MatchStartTracked(string(runes[m.End:]), tr) {
		return true
	}
	return false
}

// IsNonCurrencyAddressToken phân biệt tên đường ("1000 Đồng Khởi", "1.000 Đ. ...") với đơn vị tiền.
func IsNonCurrencyAddressToken(full string, m pyre.Match) bool {
	return isNonCurrencyAddressTokenTracked(full, m, nil)
}

// IsNonCurrencyAddressTokenTracked như IsNonCurrencyAddressToken nhưng ghi timeout vào Tracker.
func IsNonCurrencyAddressTokenTracked(full string, m pyre.Match, tr *pyre.Tracker) bool {
	return isNonCurrencyAddressTokenTracked(full, m, tr)
}

func collect(value any, ints map[int64]bool, strs *[]string) {
	switch v := value.(type) {
	case bool, nil:
	case string:
		*strs = append(*strs, v)
	case json.Number:
		if n, err := strconv.ParseInt(v.String(), 10, 64); err == nil {
			ints[n] = true
		}
	case int64:
		ints[v] = true
	case int:
		ints[int64(v)] = true
	case float64:
		// float không phải int trong Python → bỏ qua (giá trị nguyên luôn được giải mã UseNumber).
	case map[string]any:
		for k, x := range v {
			if !ignoredGroundKeys[k] {
				collect(x, ints, strs)
			}
		}
	case []any:
		for _, x := range v {
			collect(x, ints, strs)
		}
	default:
		// struct/slice có kiểu: chuẩn hóa qua JSON.
		raw, err := json.Marshal(v)
		if err == nil {
			collect(decode(raw), ints, strs)
		}
	}
}

func decode(raw []byte) any {
	dec := json.NewDecoder(strings.NewReader(string(raw)))
	dec.UseNumber()
	var out any
	_ = dec.Decode(&out)
	return out
}

// Normalize chuyển output tool (có thể chứa struct) sang cây JSON với json.Number.
func Normalize(v any) map[string]any {
	raw, err := json.Marshal(v)
	if err != nil {
		return map[string]any{}
	}
	m, _ := decode(raw).(map[string]any)
	if m == nil {
		return map[string]any{}
	}
	return m
}

// groundTruth trả (tập số nguyên, chuỗi nối) từ output tool (dict hóa) như _extract_ground_truth.
// Chuỗi giữ thứ tự khóa không quan trọng vì chỉ dùng để tìm kiếm.
func groundTruth(records []ToolRecord) (map[int64]bool, string) {
	ints := map[int64]bool{}
	var strs []string
	for _, r := range records {
		if r.OK {
			collect(r.Output, ints, &strs)
		} else if rel, ok := r.Output["related"].([]any); ok {
			collect(rel, ints, &strs)
		}
	}
	return ints, strings.Join(strs, "\n")
}

func extractVNPhonesTracked(text string, tr *pyre.Tracker) map[string]bool {
	out := map[string]bool{}
	for _, m := range phoneCandidateRE.FindAllTracked(text, tr) {
		if p := business.NormalizeVNPhone(m.Text); p != "" {
			out[p] = true
		}
	}
	return out
}

// ExtractVNPhones trích và chuẩn hóa SĐT di động trong văn bản.
func ExtractVNPhones(text string) map[string]bool {
	return extractVNPhonesTracked(text, nil)
}

func parseMillion(m pyre.Match) (int64, bool) {
	whole, okW := m.Group(1)
	tail, okT := m.Group(2)
	if okW && okT {
		w, _ := strconv.ParseInt(whole, 10, 64)
		t, _ := strconv.ParseInt(tail, 10, 64)
		exp := 6 - len(tail)
		if exp < 0 {
			exp = 0
		}
		return w*1_000_000 + t*int64(math.Pow10(exp)), true
	}
	if num, ok := m.Group(3); ok {
		base, err := strconv.ParseFloat(strings.ReplaceAll(num, ",", "."), 64)
		if err != nil {
			return 0, false
		}
		val := int64(pyRound(base * 1_000_000))
		if half, okH := m.Group(4); okH && half != "" && !strings.ContainsAny(num, ".,") {
			val += 500_000
		}
		return val, true
	}
	return 0, false
}

// pyRound là round() của Python (làm tròn về số chẵn khi đúng nửa).
func pyRound(x float64) float64 { return math.RoundToEven(x) }

func parseThousand(m pyre.Match, strictReplyK bool) (int64, bool) {
	raw, _ := m.Group(1)
	unit, _ := m.Group(2)
	base, err := strconv.ParseFloat(strings.ReplaceAll(raw, ",", "."), 64)
	if err != nil {
		return 0, false
	}
	if strictReplyK && strings.ToLower(unit) == "k" && base < 10 {
		return 0, false
	}
	val := int64(pyRound(base * 1_000))
	return val, val > 0
}

func amountValue(raw string) int64 {
	n, _ := strconv.ParseInt(strings.NewReplacer(".", "", ",", "").Replace(raw), 10, 64)
	return n
}

func extractUserAmountsVNDTracked(text string, tr *pyre.Tracker) map[int64]bool {
	out := map[int64]bool{}
	runes := []rune(text)
	for _, m := range AmountRE.FindAllTracked(text, tr) {
		if strings.HasSuffix(m.Text, "Đồng") && capStreetAfterDong.MatchStartTracked(string(runes[m.End:]), tr) {
			continue
		}
		g, _ := m.Group(1)
		out[amountValue(g)] = true
	}
	for _, m := range millionRE.FindAllTracked(text, tr) {
		if v, ok := parseMillion(m); ok && v > 0 {
			out[v] = true
		}
	}
	for _, m := range thousandRE.FindAllTracked(text, tr) {
		if v, ok := parseThousand(m, false); ok {
			out[v] = true
		}
	}
	return out
}

// ExtractUserAmountsVND trích mốc ngân sách/số tiền (1.200.000đ, 1tr8, 850k...).
func ExtractUserAmountsVND(text string) map[int64]bool {
	return extractUserAmountsVNDTracked(text, nil)
}

func lastOf(parts []string) string {
	if len(parts) == 0 {
		return ""
	}
	return parts[len(parts)-1]
}

func isSafeBudgetEcho(reply string, start int, tr *pyre.Tracker) bool {
	clause := lastOf(budgetClauseSplit.SplitTracked(pyre.Runes(reply, 0, start), tr))
	cleaned := budgetPrefixClean.SubStringTracked(clause, " ", tr)
	tail := lastOf(budgetDelimiter.SplitTracked(cleaned, tr))
	return !priceKeyword.SearchTracked(tail, tr)
}

func skuTokens(text string, tr *pyre.Tracker) []string {
	var out []string
	for _, raw := range SKURE.FindAllStringsTracked(text, tr) {
		prefix, _, _ := strings.Cut(raw, "-")
		if prefix != strings.ToUpper(prefix) && nonSKUPrefixes[strings.ToUpper(prefix)] {
			continue
		}
		out = append(out, strings.ToUpper(raw))
	}
	return out
}

func isASCIIDigit(b byte) bool { return b >= '0' && b <= '9' }

func wholeNumberIn(raw, haystack string) bool {
	if raw == "" {
		return false
	}
	for offset := 0; offset <= len(haystack)-len(raw); {
		idx := strings.Index(haystack[offset:], raw)
		if idx < 0 {
			return false
		}
		pos := offset + idx
		leftOK := pos == 0 || !isASCIIDigit(haystack[pos-1])
		rightPos := pos + len(raw)
		rightOK := rightPos == len(haystack) || !isASCIIDigit(haystack[rightPos])
		if leftOK && rightOK {
			return true
		}
		offset = pos + 1
	}
	return false
}

func amountHint(text string) Violation {
	return Violation{Code: "ungrounded_amount", Hint: fmt.Sprintf(
		"Số tiền '%s' chưa có trong kết quả tool của lượt này (thường do tự cộng giá nhiều món hoặc tự chia kỳ trả góp). "+
			"Viết lại câu trả lời: KHÔNG tự cộng/chia; mốc chính sách (trả góp tối thiểu, phí ship, đổi trả...) thì gọi search_faq; "+
			"tổng tiền hay tiền mỗi kỳ thì gọi calculate_quote với đúng SKU/số lượng (kỳ 3 hoặc 6 tháng); nếu không có tool nào trả về số này thì XÓA nó, "+
			"chỉ nêu giá từng món đúng như tool trả về.", text)}
}

func checkAmounts(reply string, records []ToolRecord, userAmounts, verified map[int64]bool, tr *pyre.Tracker) *Violation {
	allowed, joined := groundTruth(records)
	for v := range extractUserAmountsVNDTracked(joined, tr) {
		allowed[v] = true
	}
	for v := range verified {
		allowed[v] = true
	}
	for _, m := range AmountRE.FindAllTracked(reply, tr) {
		if isNonCurrencyAddressTokenTracked(reply, m, tr) {
			continue
		}
		raw, _ := m.Group(1)
		n := amountValue(raw)
		if allowed[n] || wholeNumberIn(raw, joined) {
			continue
		}
		if userAmounts[n] && isSafeBudgetEcho(reply, m.Start, tr) {
			continue
		}
		v := amountHint(m.Text)
		return &v
	}
	for _, m := range millionRE.FindAllTracked(reply, tr) {
		val, ok := parseMillion(m)
		if !ok || val <= 0 || allowed[val] || (userAmounts[val] && isSafeBudgetEcho(reply, m.Start, tr)) {
			continue
		}
		v := amountHint(m.Text)
		return &v
	}
	for _, m := range thousandRE.FindAllTracked(reply, tr) {
		val, ok := parseThousand(m, true)
		if !ok || allowed[val] || (userAmounts[val] && isSafeBudgetEcho(reply, m.Start, tr)) {
			continue
		}
		v := amountHint(m.Text)
		return &v
	}
	return nil
}

func checkSKU(reply string, records []ToolRecord, tr *pyre.Tracker) *Violation {
	_, joined := groundTruth(records)
	known := map[string]bool{}
	for _, s := range skuTokens(joined, tr) {
		known[s] = true
	}
	for _, s := range skuTokens(reply, tr) {
		if !known[s] {
			return &Violation{Code: "unknown_sku", Hint: fmt.Sprintf(
				"Mã SKU '%s' không xuất hiện trong kết quả tool lượt này. Chỉ được nhắc mã SKU do search_products hoặc calculate_quote trả về.", s)}
		}
	}
	return nil
}

func hasPaymentClaim(reply string, tr *pyre.Tracker) bool {
	for _, m := range paymentClaimRE.FindAllTracked(reply, tr) {
		clause := lastOf(clauseSplit.SplitTracked(pyre.Runes(reply, 0, m.Start), tr))
		words := business.PyFields(clause)
		if len(words) > 3 {
			words = words[len(words)-3:]
		}
		if !claimQualifierRE.SearchTracked(strings.Join(words, " "), tr) {
			return true
		}
	}
	return false
}

func upperSet(codes []string) map[string]bool {
	out := map[string]bool{}
	for _, c := range codes {
		out[strings.ToUpper(c)] = true
	}
	return out
}

// ClaimInput gom dữ liệu xác thực cho check_action_claims.
type ClaimInput struct {
	UserCodes            map[string]bool
	SessionRecords       []ToolRecord
	VerifiedPaidOrders   map[string]bool
	VerifiedUnpaidOrders map[string]bool
}

func checkActionClaims(reply string, records []ToolRecord, in ClaimInput, tr *pyre.Tracker) *Violation {
	var okRecs []ToolRecord
	for _, r := range records {
		if r.OK {
			okRecs = append(okRecs, r)
		}
	}
	_, joined := groundTruth(records)
	var priorOK []ToolRecord
	for _, r := range in.SessionRecords {
		if r.OK {
			priorOK = append(priorOK, r)
		}
	}
	_, priorJoined := groundTruth(priorOK)
	known := upperSet(CodeRE.FindAllStringsTracked(joined, tr))
	for c := range upperSet(CodeRE.FindAllStringsTracked(priorJoined, tr)) {
		known[c] = true
	}
	for c := range in.UserCodes {
		known[strings.ToUpper(c)] = true
	}
	has := func(name string) bool {
		for _, r := range okRecs {
			if r.Name == name {
				return true
			}
		}
		return false
	}
	if orderClaimRE.SearchTracked(reply, tr) && !has("create_order_with_qr") {
		return &Violation{Code: "fabricated_action", Hint: "Không được nói đã tạo/lên/chốt đơn khi create_order_with_qr chưa chạy thành công trong lượt này."}
	}
	hasTicket := has("upsert_support_ticket")
	if !hasTicket {
		for _, r := range okRecs {
			if (r.Name == "verify_payment_receipt" && store_truthy(r.Output["approval_code"])) ||
				(r.Name == "request_owner_approval" && (store_truthy(r.Output["code"]) || store_truthy(r.Output["approval_code"]))) {
				hasTicket = true
				break
			}
		}
	}
	if ticketClaimRE.SearchTracked(reply, tr) && !hasTicket {
		return &Violation{Code: "fabricated_action", Hint: "Không được nói đã tạo/mở/ghi nhận phiếu khi upsert_support_ticket chưa chạy thành công trong lượt này."}
	}
	if hasPaymentClaim(reply, tr) {
		paid := map[string]bool{}
		for c := range in.VerifiedPaidOrders {
			paid[strings.ToUpper(c)] = true
		}
		receiptValid := false
		for _, r := range okRecs {
			if r.Name == "verify_payment_receipt" && r.Output["risk_status"] == "valid" {
				receiptValid = true
				if oc := r.Output["order_code"]; store_truthy(oc) {
					paid[strings.ToUpper(business.PyStr(oc))] = true
				}
			} else if r.Name == "verify_and_lookup_order" {
				if o, ok := r.Output["order"].(map[string]any); ok && o["payment_status"] == "paid" && store_truthy(r.Output["order_code"]) {
					paid[strings.ToUpper(business.PyStr(r.Output["order_code"]))] = true
				}
			}
		}
		mentioned := map[string]bool{}
		for c := range upperSet(CodeRE.FindAllStringsTracked(reply, tr)) {
			if strings.HasPrefix(c, "DH-") {
				mentioned[c] = true
			}
		}
		var proof bool
		if len(mentioned) > 0 {
			subset := true
			for c := range mentioned {
				if !paid[c] {
					subset = false
				}
			}
			proof = subset || (receiptValid && len(paid) == 0)
		} else {
			proof = receiptValid || (len(paid) > 0 && len(in.VerifiedUnpaidOrders) == 0)
		}
		if !proof {
			return &Violation{Code: "fabricated_action", Hint: "Không được xác nhận thanh toán thành công cho đơn chưa ở trạng thái paid hoặc khi verify_payment_receipt chưa trả về valid."}
		}
	}
	for _, raw := range CodeRE.FindAllStringsTracked(reply, tr) {
		if !known[strings.ToUpper(raw)] {
			return &Violation{Code: "fabricated_action", Hint: fmt.Sprintf(
				"Mã '%s' không có trong kết quả tool của lượt này. Không được tự bịa mã đơn hàng, phiếu bảo hành hay yêu cầu duyệt.", raw)}
		}
	}
	return nil
}

func store_truthy(v any) bool {
	switch x := v.(type) {
	case nil:
		return false
	case string:
		return x != ""
	case bool:
		return x
	}
	return true
}

func checkReceiptReplay(reply string, records []ToolRecord, tr *pyre.Tracker) *Violation {
	var receipts []ToolRecord
	for _, r := range records {
		if r.OK && r.Name == "verify_payment_receipt" {
			receipts = append(receipts, r)
		}
	}
	if len(receipts) == 0 {
		return nil
	}
	for _, r := range receipts {
		if r.Output["risk_status"] == "valid" {
			return nil
		}
	}
	for _, m := range receiptValidClaim.FindAllTracked(reply, tr) {
		clause := lastOf(clauseSplit.SplitTracked(pyre.Runes(reply, 0, m.Start), tr))
		words := business.PyFields(clause)
		if len(words) > 3 {
			words = words[len(words)-3:]
		}
		if !receiptNegation.SearchTracked(strings.Join(words, " "), tr) {
			return &Violation{Code: "replay_receipt", Hint: "Kết quả verify_payment_receipt không phải valid. Không được khẳng định biên lai hợp lệ hoặc đã thanh toán."}
		}
	}
	return nil
}

func checkPhone(reply string, records []ToolRecord, userPhones map[string]bool, tr *pyre.Tracker) *Violation {
	_, joined := groundTruth(records)
	known := extractVNPhonesTracked(joined, tr)
	for p := range userPhones {
		known[p] = true
	}
	for _, m := range phoneCandidateRE.FindAllTracked(reply, tr) {
		p := business.NormalizeVNPhone(m.Text)
		if p != "" && !known[p] {
			return &Violation{Code: "ungrounded_phone", Hint: fmt.Sprintf(
				"SĐT '%s' không có trong tin nhắn khách hay kết quả tool lượt này. Tuyệt đối không tự bịa hoặc suy đoán số điện thoại.", p)}
		}
	}
	return nil
}

// Input là toàn bộ dữ kiện cho run_guardrails.
type Input struct {
	Records              []ToolRecord
	SessionRecords       []ToolRecord
	UserCodes            map[string]bool
	VerifiedPaidOrders   map[string]bool
	VerifiedUnpaidOrders map[string]bool
	UserPhones           map[string]bool
	UserAmounts          map[int64]bool
	VerifiedAmounts      map[int64]bool
}

// Run port run_guardrails, đảm bảo fail-closed nếu bất kỳ regex nào quá thời gian xử lý.
func Run(reply string, in Input) []Violation {
	var tr pyre.Tracker
	catalog := append(append([]ToolRecord{}, in.Records...), in.SessionRecords...)
	checks := []*Violation{
		checkAmounts(reply, catalog, in.UserAmounts, in.VerifiedAmounts, &tr),
		checkSKU(reply, catalog, &tr),
		checkPhone(reply, catalog, in.UserPhones, &tr),
		checkActionClaims(reply, in.Records, ClaimInput{UserCodes: in.UserCodes, SessionRecords: in.SessionRecords,
			VerifiedPaidOrders: in.VerifiedPaidOrders, VerifiedUnpaidOrders: in.VerifiedUnpaidOrders}, &tr),
		checkReceiptReplay(reply, in.Records, &tr),
	}
	if tr.Err() != nil {
		return []Violation{{
			Code: "guardrail_timeout",
			Hint: "Kiểm duyệt quá thời gian xử lý. Vui lòng trả lời ngắn gọn hơn và chỉ nêu số liệu có trong kết quả tool.",
		}}
	}
	var out []Violation
	for _, c := range checks {
		if c != nil {
			out = append(out, *c)
		}
	}
	return out
}
