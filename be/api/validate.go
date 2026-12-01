package api

import (
	"fmt"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"unicode/utf8"
)

// Errs gom các lỗi 422 kiểu Pydantic của một request.
type Errs []ValidationErrorItem

// Add thêm một lỗi.
func (e *Errs) Add(item ValidationErrorItem) { *e = append(*e, item) }

// Write trả 422 nếu có lỗi; trả true khi đã ghi response.
func (e Errs) Write(w http.ResponseWriter) bool {
	if len(e) == 0 {
		return false
	}
	WriteValidationError(w, e)
	return true
}

// Missing là lỗi thiếu trường bắt buộc.
func Missing(loc ...any) ValidationErrorItem {
	return ValidationErrorItem{Type: "missing", Loc: loc, Msg: "Field required", Input: nil}
}

// TooLong là lỗi string_too_long.
func TooLong(value string, maxLen int, loc ...any) ValidationErrorItem {
	return ValidationErrorItem{
		Type: "string_too_long", Loc: loc, Input: value,
		Msg: fmt.Sprintf("String should have at most %d character%s", maxLen, plural(maxLen)),
		Ctx: map[string]any{"max_length": maxLen},
	}
}

// TooShort là lỗi string_too_short.
func TooShort(value string, minLen int, loc ...any) ValidationErrorItem {
	return ValidationErrorItem{
		Type: "string_too_short", Loc: loc, Input: value,
		Msg: fmt.Sprintf("String should have at least %d character%s", minLen, plural(minLen)),
		Ctx: map[string]any{"min_length": minLen},
	}
}

func plural(n int) string {
	if n == 1 {
		return ""
	}
	return "s"
}

// CheckLen kiểm độ dài theo ký tự (rune) như Pydantic.
func CheckLen(errs *Errs, value string, minLen, maxLen int, loc ...any) {
	n := utf8.RuneCountInString(value)
	if minLen > 0 && n < minLen {
		errs.Add(TooShort(value, minLen, loc...))
	} else if maxLen > 0 && n > maxLen {
		errs.Add(TooLong(value, maxLen, loc...))
	}
}

// IntBounds là lỗi ge/le/gt cho số nguyên.
func IntBounds(errs *Errs, value int64, input any, ge, le *int64, gt *int64, loc ...any) {
	switch {
	case gt != nil && value <= *gt:
		errs.Add(ValidationErrorItem{Type: "greater_than", Loc: loc, Input: input,
			Msg: fmt.Sprintf("Input should be greater than %d", *gt), Ctx: map[string]any{"gt": *gt}})
	case ge != nil && value < *ge:
		errs.Add(ValidationErrorItem{Type: "greater_than_equal", Loc: loc, Input: input,
			Msg: fmt.Sprintf("Input should be greater than or equal to %d", *ge), Ctx: map[string]any{"ge": *ge}})
	case le != nil && value > *le:
		errs.Add(ValidationErrorItem{Type: "less_than_equal", Loc: loc, Input: input,
			Msg: fmt.Sprintf("Input should be less than or equal to %d", *le), Ctx: map[string]any{"le": *le}})
	}
}

// I64 trả con trỏ int64 cho tham số ge/le.
func I64(v int64) *int64 { return &v }

// QueryValues phân tích query string khoan dung như urllib.parse.parse_qsl: chuỗi escape hỏng
// (vd "%") được giữ nguyên thay vì bỏ cả cặp như url.ParseQuery.
func QueryValues(r *http.Request) url.Values {
	out := url.Values{}
	for _, part := range strings.Split(r.URL.RawQuery, "&") {
		if part == "" {
			continue
		}
		key, val, _ := strings.Cut(part, "=")
		out[pyUnquote(key)] = append(out[pyUnquote(key)], pyUnquote(val))
	}
	return out
}

func pyUnquote(s string) string {
	s = strings.ReplaceAll(s, "+", " ")
	var b strings.Builder
	for i := 0; i < len(s); i++ {
		if s[i] == '%' && i+2 < len(s) && isHex(s[i+1]) && isHex(s[i+2]) {
			n, _ := strconv.ParseUint(s[i+1:i+3], 16, 8)
			b.WriteByte(byte(n))
			i += 2
			continue
		}
		b.WriteByte(s[i])
	}
	return strings.ToValidUTF8(b.String(), "�")
}

func isHex(c byte) bool {
	return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F')
}

// QueryInt đọc tham số query số nguyên có mặc định và giới hạn.
func QueryInt(r *http.Request, errs *Errs, name string, def int64, ge, le *int64) int64 {
	raw, ok := QueryValues(r)[name]
	if !ok || len(raw) == 0 {
		return def
	}
	val := raw[len(raw)-1]
	n, err := strconv.ParseInt(strings.TrimSpace(val), 10, 64)
	if err != nil {
		errs.Add(ValidationErrorItem{Type: "int_parsing", Loc: []any{"query", name}, Input: val,
			Msg: "Input should be a valid integer, unable to parse string as an integer"})
		return def
	}
	IntBounds(errs, n, val, ge, le, nil, "query", name)
	return n
}

// QueryString đọc tham số query chuỗi (giá trị cuối nếu lặp) và kiểm max_length.
func QueryString(r *http.Request, errs *Errs, name string, maxLen int) (string, bool) {
	raw, ok := QueryValues(r)[name]
	if !ok || len(raw) == 0 {
		return "", false
	}
	val := raw[len(raw)-1]
	if maxLen > 0 {
		CheckLen(errs, val, 0, maxLen, "query", name)
	}
	return val, true
}
