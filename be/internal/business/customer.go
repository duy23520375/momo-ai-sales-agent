// Package business chứa domain logic thuần Go port từ be/app/services/*: khách hàng, giá,
// đơn, thanh toán, phê duyệt và hậu mãi. Tiền là int64 VND.
package business

import (
	"encoding/json"
	"math"
	"regexp"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"

	"golang.org/x/text/unicode/norm"
)

const DefaultCustomerName = "Khách hàng"

var (
	vnPhoneRE     = regexp.MustCompile(`^0[35789]\d{8}$`)
	EmailRE       = regexp.MustCompile(`^[^@\s]+@[^@\s]+\.[^@\s]+$`)
	phoneStripRE  = regexp.MustCompile(`[\s.\-()]`)
	nullStrings   = map[string]bool{"null": true, "none": true, "n/a": true}
	retailAliases = map[string]bool{"retail": true, "b2c": true, "ca nhan": true, "cá nhân": true, "le": true, "lẻ": true}
	b2bAliases    = map[string]bool{
		"b2b": true, "company": true, "enterprise": true, "doanh nghiep": true, "doanh nghiệp": true,
		"cong ty": true, "công ty": true, "si": true, "sỉ": true, "hot b2b": true, "hot_b2b": true,
	}
)

// PyIsSpace khớp str.isspace() của Python (thêm \x1c–\x1f so với unicode.IsSpace).
func PyIsSpace(r rune) bool {
	return unicode.IsSpace(r) || (r >= 0x1c && r <= 0x1f)
}

// PyFields tách theo khoảng trắng như str.split() của Python.
func PyFields(s string) []string {
	return strings.FieldsFunc(s, PyIsSpace)
}

// PyStrip bỏ khoảng trắng đầu/cuối như str.strip() của Python.
func PyStrip(s string) string {
	return strings.TrimFunc(s, PyIsSpace)
}

// TruncateRunes cắt chuỗi tối đa n ký tự (code point) như s[:n] của Python.
func TruncateRunes(s string, n int) string {
	if utf8.RuneCountInString(s) <= n {
		return s
	}
	i := 0
	for pos := range s {
		if i == n {
			return s[:pos]
		}
		i++
	}
	return s
}

// SanitizeSingleLine port sanitize_single_line_text: NFKC, bỏ ký tự điều khiển, gộp xuống
// dòng/khoảng trắng, tùy chọn khử ngoặc vuông, cắt maxLength ký tự. "" tương đương None.
func SanitizeSingleLine(raw string, maxLength int, neutralizeBrackets bool) string {
	normalized := norm.NFKC.String(raw)
	var b strings.Builder
	for _, r := range normalized {
		if PyIsSpace(r) {
			b.WriteByte(' ')
			continue
		}
		if unicode.In(r, unicode.C) || !isAssigned(r) {
			continue
		}
		b.WriteRune(r)
	}
	cleaned := strings.Join(PyFields(b.String()), " ")
	if neutralizeBrackets {
		cleaned = strings.NewReplacer("[", "(", "]", ")").Replace(cleaned)
	}
	return PyStrip(TruncateRunes(cleaned, maxLength))
}

func isAssigned(r rune) bool {
	return unicode.In(r, unicode.L, unicode.M, unicode.N, unicode.P, unicode.S, unicode.Z, unicode.C)
}

// CleanOptStr port _clean_opt_str: "" khi rỗng hoặc là chuỗi null/none/n/a.
func CleanOptStr(raw *string, maxLength int, neutralizeBrackets bool) string {
	if raw == nil {
		return ""
	}
	cleaned := SanitizeSingleLine(*raw, maxLength, neutralizeBrackets)
	if nullStrings[strings.ToLower(cleaned)] {
		return ""
	}
	return cleaned
}

// NormalizeVNPhone chuẩn hóa SĐT di động 10 số về dạng 0xxxxxxxxx; "" nếu không hợp lệ.
func NormalizeVNPhone(raw string) string {
	if PyStrip(raw) == "" {
		return ""
	}
	cleaned := phoneStripRE.ReplaceAllString(PyStrip(raw), "")
	if strings.HasPrefix(cleaned, "+84") {
		cleaned = "0" + cleaned[3:]
	} else if strings.HasPrefix(cleaned, "84") && utf8.RuneCountInString(cleaned) == 11 {
		cleaned = "0" + cleaned[2:]
	}
	if !vnPhoneRE.MatchString(cleaned) {
		return ""
	}
	return cleaned
}

// NormalizeCustomerType trả "retail"/"b2b", "" nếu trống; ok=false nếu giá trị lạ.
func NormalizeCustomerType(raw *string) (string, bool) {
	cleaned := CleanOptStr(raw, 500, false)
	if cleaned == "" {
		return "", true
	}
	key := strings.Join(PyFields(strings.ToLower(cleaned)), " ")
	if retailAliases[key] {
		return "retail", true
	}
	if b2bAliases[key] {
		return "b2b", true
	}
	return "", false
}

// ToolError là kết quả lỗi chuẩn của tool {ok:false,error,message}.
func ToolError(code, message string) map[string]any {
	return map[string]any{"ok": false, "error": code, "message": message}
}

// CustomerUpsert là dữ liệu khách đã chuẩn hóa.
type CustomerUpsert struct {
	Phone        string
	Name         string
	Email        string
	CustomerType string
	ProfilePatch map[string]any
	PatchOrder   []string
}

// CustomerInput là tham số thô của save_customer_profile (giá trị JSON của LLM).
type CustomerInput struct {
	Phone, Name, Device, CustomerType, Email, Company, TaxID, Address, Notes *string
	Budget                                                                   any
}

// PrepareCustomerUpsert port prepare_customer_upsert.
func PrepareCustomerUpsert(in CustomerInput) (*CustomerUpsert, map[string]any) {
	cleanPhone := CleanOptStr(in.Phone, 500, false)
	if cleanPhone == "" {
		return nil, ToolError("MISSING_PHONE", "Anh/chị vui lòng cung cấp số điện thoại để em lưu và tra cứu hồ sơ ạ.")
	}
	phone := NormalizeVNPhone(cleanPhone)
	if phone == "" {
		return nil, ToolError("INVALID_PHONE", "Số điện thoại chưa đúng định dạng 10 số Việt Nam (vd 0901234567).")
	}
	up, errOut := PrepareCustomerFields(in)
	if errOut != nil {
		return nil, errOut
	}
	up.Phone = phone
	return up, nil
}

// PrepareCustomerFields kiểm tra/chuẩn hóa các trường hồ sơ (trừ SĐT), dùng cả khi khách chưa cho SĐT
// để ghi nhận tạm vào phiên chat.
func PrepareCustomerFields(in CustomerInput) (*CustomerUpsert, map[string]any) {
	var budget *int64
	invalidBudget := ToolError("INVALID_BUDGET", "Ngân sách dự kiến cần là số nguyên VND lớn hơn 0đ ạ.")
	if in.Budget != nil {
		skip := false
		if s, ok := in.Budget.(string); ok && CleanOptStr(&s, 500, false) == "" {
			skip = true
		}
		if !skip {
			n, ok := pyInt(in.Budget)
			if !ok {
				return nil, invalidBudget
			}
			if n <= 0 {
				return nil, ToolError("INVALID_BUDGET", "Ngân sách dự kiến cần lớn hơn 0đ ạ.")
			}
			budget = &n
		}
	}

	email := CleanOptStr(in.Email, 500, false)
	if email != "" && !EmailRE.MatchString(email) {
		return nil, ToolError("INVALID_EMAIL", "Địa chỉ email chưa đúng định dạng, anh/chị kiểm tra lại giúp em ạ.")
	}
	ctype, ok := NormalizeCustomerType(in.CustomerType)
	if !ok {
		return nil, ToolError("INVALID_CUSTOMER_TYPE", "Loại khách hàng chỉ hỗ trợ khách lẻ (retail) hoặc doanh nghiệp (b2b).")
	}
	up := &CustomerUpsert{
		Name: CleanOptStr(in.Name, 120, true), Email: email, ProfilePatch: map[string]any{},
	}
	set := func(key, val string) {
		if val != "" {
			up.ProfilePatch[key] = val
			up.PatchOrder = append(up.PatchOrder, key)
		}
	}
	set("device", CleanOptStr(in.Device, 255, true))
	if budget != nil {
		up.ProfilePatch["budget"] = *budget
		up.PatchOrder = append(up.PatchOrder, "budget")
	}
	company := CleanOptStr(in.Company, 255, true)
	taxID := CleanOptStr(in.TaxID, 32, true)
	set("company", company)
	set("tax_id", taxID)
	set("address", CleanOptStr(in.Address, 500, true))
	set("notes", CleanOptStr(in.Notes, 500, true))
	if ctype == "" && (company != "" || taxID != "") {
		ctype = "b2b"
	}
	up.CustomerType = ctype
	return up, nil
}

// pyInt port int(x) cho giá trị JSON: bool bị chặn, float phải nguyên, chuỗi phải là số nguyên.
func pyInt(v any) (int64, bool) {
	switch x := v.(type) {
	case bool:
		return 0, false
	case float64:
		if x != math.Trunc(x) || math.IsInf(x, 0) || math.IsNaN(x) {
			return 0, false
		}
		return int64(x), true
	case json.Number:
		if n, err := strconv.ParseInt(x.String(), 10, 64); err == nil {
			return n, true
		}
		f, err := x.Float64()
		if err != nil || f != math.Trunc(f) {
			return 0, false
		}
		return int64(f), true
	case int:
		return int64(x), true
	case int64:
		return x, true
	case string:
		n, err := strconv.ParseInt(strings.ReplaceAll(PyStrip(x), "_", ""), 10, 64)
		return n, err == nil
	}
	return 0, false
}

// PyInt xuất pyInt cho package khác.
func PyInt(v any) (int64, bool) { return pyInt(v) }
